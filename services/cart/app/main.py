"""cart: ShopVerse shopping carts, stored in Redis, product details checked with catalog.

Endpoints:
  GET    /health                              liveness (never checks dependencies)
  GET    /ready                               readiness: can we reach Redis? (catalog is NOT required:
                                              without it we can still show carts)
  GET    /carts/{cart_id}                     the cart with items and totals
  POST   /carts/{cart_id}/items               add a product   {"product_id": "...", "quantity": 2}
  PUT    /carts/{cart_id}/items/{product_id}  set quantity    {"quantity": 3}   (0 = remove)
  DELETE /carts/{cart_id}/items/{product_id}  remove a product
  DELETE /carts/{cart_id}                     empty the cart
"""

import logging
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError

from app import logs, metrics, store, tracing
from app.catalog_client import Catalog, CatalogUnavailable
from app.models import AddItem, Cart, CartItem, SetQuantity

logs.setup("cart")  # JSON logs with request ids (step 2.2)
log = logging.getLogger("cart")

CartId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


@asynccontextmanager
async def lifespan(app: FastAPI):
    metrics.start_server_from_env()  # /metrics on METRICS_PORT (Kubernetes only)
    store.connect()
    app.state.catalog = Catalog()
    yield
    await app.state.catalog.aclose()
    await store.disconnect()


app = FastAPI(title="cart", lifespan=lifespan)
metrics.install(app)  # RED metrics for every request (step 2.1)
logs.install(app)     # request id + JSON access log for every request (step 2.2)
tracing.setup("cart", app, instrument=("redis",))  # traces, incl. Redis calls (step 2.3; keep last)


def get_catalog(request: Request) -> Catalog:
    # A FastAPI "dependency": endpoints ask for it, and tests can swap in a fake catalog.
    return request.app.state.catalog


@app.exception_handler(RedisError)
async def redis_error(request: Request, exc: RedisError) -> JSONResponse:
    log.error("redis error", extra={"method": request.method, "path": request.url.path, "error": f"{type(exc).__name__}: {exc}"})
    metrics.DEPENDENCY_ERRORS.labels("redis", type(exc).__name__).inc()
    return JSONResponse(status_code=503, content={"detail": "cart storage unavailable"})


@app.exception_handler(CatalogUnavailable)
async def catalog_error(request: Request, exc: CatalogUnavailable) -> JSONResponse:
    log.error("catalog unavailable", extra={"method": request.method, "path": request.url.path, "error": str(exc)})
    metrics.DEPENDENCY_ERRORS.labels("catalog", str(exc).split(":")[0]).inc()
    return JSONResponse(status_code=503, content={"detail": "catalog unavailable"})


async def build_cart(cart_id: str) -> Cart:
    quantities, products, ttl = await store.load(cart_id)
    items = [
        CartItem(
            product_id=pid,
            name=products.get(pid, {}).get("name", "(unknown)"),
            price_cents=products.get(pid, {}).get("price_cents", 0),
            quantity=qty,
            line_total_cents=qty * products.get(pid, {}).get("price_cents", 0),
        )
        for pid, qty in sorted(quantities.items())
    ]
    return Cart(
        cart_id=cart_id,
        items=items,
        item_count=sum(i.quantity for i in items),
        total_cents=sum(i.line_total_cents for i in items),
        expires_in_seconds=ttl,
    )


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> JSONResponse:
    try:
        await store.ping()
        return JSONResponse({"status": "ready", "redis": "ok"})
    except RedisError:
        return JSONResponse({"status": "not ready", "redis": "unreachable"}, status_code=503)


@app.get("/carts/{cart_id}")
async def get_cart(cart_id: CartId) -> Cart:
    return await build_cart(cart_id)


@app.post("/carts/{cart_id}/items", status_code=201)
async def add_item(cart_id: CartId, item: AddItem, catalog: Catalog = Depends(get_catalog)) -> Cart:
    product = await catalog.get_product(item.product_id)  # may raise CatalogUnavailable -> 503
    if product is None:
        raise HTTPException(status_code=404, detail="product not found in catalog")
    # Stock check and add happen together, atomically, inside Redis (see store.ADD_IF_IN_STOCK)
    new_quantity = await store.add_item(
        cart_id, item.product_id, item.quantity, product["stock"], product["name"], product["price_cents"]
    )
    if new_quantity is None:
        raise HTTPException(status_code=409, detail=f"only {product['stock']} in stock")
    return await build_cart(cart_id)


@app.put("/carts/{cart_id}/items/{product_id}")
async def set_quantity(cart_id: CartId, product_id: str, body: SetQuantity) -> Cart:
    if not await store.set_quantity(cart_id, product_id, body.quantity):
        raise HTTPException(status_code=404, detail="product not in cart")
    return await build_cart(cart_id)


@app.delete("/carts/{cart_id}/items/{product_id}")
async def remove_item(cart_id: CartId, product_id: str) -> Cart:
    if not await store.remove_item(cart_id, product_id):
        raise HTTPException(status_code=404, detail="product not in cart")
    return await build_cart(cart_id)


@app.delete("/carts/{cart_id}", status_code=204)
async def clear_cart(cart_id: CartId) -> Response:
    await store.clear(cart_id)
    return Response(status_code=204)
