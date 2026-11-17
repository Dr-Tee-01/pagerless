"""catalog: the ShopVerse product catalog, backed by MongoDB.

Endpoints:
  GET    /health              liveness: is the process alive? (does NOT check the DB, see below)
  GET    /ready               readiness: can we reach the DB right now?
  GET    /products            list/search: ?category= &q= &min_price= &max_price= &limit= &skip=
  GET    /products/{id}       one product
  POST   /products            create
  PATCH  /products/{id}       change some fields
  DELETE /products/{id}       delete
  GET    /categories          each category with its product count (an aggregation pipeline)
"""

import logging
from contextlib import asynccontextmanager

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from app import db, logs, metrics, pricing, tracing
from app.models import Product, ProductIn, ProductUpdate

logs.setup("catalog")  # JSON logs with request ids (step 2.2)
log = logging.getLogger("catalog")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once at startup (before the first request) and once at shutdown.
    metrics.start_server_from_env()  # /metrics on METRICS_PORT (Kubernetes only)
    pricing.load_rules()
    db.connect()
    try:
        await db.ensure_indexes()
    except PyMongoError as exc:
        # Don't crash if the DB isn't up yet: /ready will report it, and Kubernetes
        # won't send traffic until it recovers. (Crashing would just cause restart loops.)
        log.warning("could not create indexes at startup", extra={"error": f"{type(exc).__name__}: {exc}"})
    yield
    await db.disconnect()


app = FastAPI(title="catalog", lifespan=lifespan)
pricing.install(app)  # pricing hooks (step 3.3 bad-release builds; see app/pricing.py)
metrics.install(app)  # RED metrics for every request (step 2.1)
logs.install(app)     # request id + JSON access log for every request (step 2.2)
tracing.setup("catalog", app, instrument=("pymongo",))  # traces, incl. MongoDB calls (step 2.3; keep last)


@app.exception_handler(PyMongoError)
async def database_error(request: Request, exc: PyMongoError) -> JSONResponse:
    # Any database failure becomes a clear "503 Service Unavailable" instead of a crash (500).
    log.error("database error", extra={"method": request.method, "path": request.url.path, "error": f"{type(exc).__name__}: {exc}"})
    metrics.DEPENDENCY_ERRORS.labels("mongo", type(exc).__name__).inc()
    return JSONResponse(status_code=503, content={"detail": "database unavailable"})


def to_product(doc: dict) -> Product:
    """Mongo stores the id as `_id` (an ObjectId); the API returns it as a string `id`."""
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    doc.pop("score", None)  # text-search relevance score, internal only
    return Product(**doc)


def parse_id(product_id: str) -> ObjectId:
    if not ObjectId.is_valid(product_id):
        raise HTTPException(status_code=404, detail="product not found")
    return ObjectId(product_id)


@app.get("/health")
def health() -> dict:
    # Liveness must NOT depend on the database. If it did, a DB outage would make
    # Kubernetes restart every catalog pod, which can't fix the DB and adds chaos.
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> JSONResponse:
    try:
        await db.ping()
        return JSONResponse({"status": "ready", "database": "ok"})
    except PyMongoError:
        return JSONResponse({"status": "not ready", "database": "unreachable"}, status_code=503)


@app.get("/products")
async def list_products(
    category: str | None = None,
    q: str | None = Query(default=None, description="full-text search"),
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    skip: int = Query(default=0, ge=0),
) -> dict:
    pricing.apply_rules()
    query: dict = {}
    if category:
        query["category"] = category
    if min_price is not None or max_price is not None:
        query["price_cents"] = {}
        if min_price is not None:
            query["price_cents"]["$gte"] = min_price
        if max_price is not None:
            query["price_cents"]["$lte"] = max_price

    if q:
        # $text uses the text_search index; sort by how well each product matches.
        query["$text"] = {"$search": q}
        cursor = (
            db.products()
            .find(query, {"score": {"$meta": "textScore"}})
            .sort([("score", {"$meta": "textScore"})])
        )
    else:
        cursor = db.products().find(query).sort("price_cents", 1)

    docs = await cursor.skip(skip).limit(limit).to_list()
    total = await db.products().count_documents(query)
    return {"items": [to_product(d) for d in docs], "count": len(docs), "total": total}


@app.get("/products/{product_id}")
async def get_product(product_id: str) -> Product:
    pricing.apply_rules()
    doc = await db.products().find_one({"_id": parse_id(product_id)})
    if doc is None:
        raise HTTPException(status_code=404, detail="product not found")
    return to_product(doc)


@app.post("/products", status_code=201)
async def create_product(product: ProductIn) -> Product:
    doc = product.model_dump()
    result = await db.products().insert_one(doc)  # Mongo adds an `_id` to doc
    return to_product({**doc, "_id": result.inserted_id})


@app.patch("/products/{product_id}")
async def update_product(product_id: str, changes: ProductUpdate) -> Product:
    fields = changes.model_dump(exclude_unset=True)  # only the fields the client sent
    if not fields:
        raise HTTPException(status_code=422, detail="no fields to update")
    doc = await db.products().find_one_and_update(
        {"_id": parse_id(product_id)},
        {"$set": fields},
        return_document=ReturnDocument.AFTER,  # give back the updated version
    )
    if doc is None:
        raise HTTPException(status_code=404, detail="product not found")
    return to_product(doc)


@app.delete("/products/{product_id}", status_code=204)
async def delete_product(product_id: str) -> Response:
    result = await db.products().delete_one({"_id": parse_id(product_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="product not found")
    return Response(status_code=204)


@app.get("/categories")
async def categories() -> list[dict]:
    # An aggregation pipeline: documents flow through stages, like an assembly line.
    pipeline = [
        {"$group": {"_id": "$category", "products": {"$sum": 1}, "avg_price_cents": {"$avg": "$price_cents"}}},
        {"$sort": {"products": -1}},
        {"$project": {"_id": 0, "category": "$_id", "products": 1, "avg_price_cents": {"$round": ["$avg_price_cents", 0]}}},
    ]
    cursor = await db.products().aggregate(pipeline)
    return await cursor.to_list()
