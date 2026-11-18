"""orders: ShopVerse checkout (step 5.2). Turns a cart into an order and announces it on Kafka.

Endpoints:
  GET  /health              liveness (never checks dependencies)
  GET  /ready               readiness: can we reach MongoDB? (Kafka is NOT required: see the outbox)
  GET  /status              Kafka producer/consumer state, orders not yet published
  POST /orders              checkout  {"cart_id": "priya"} + header Idempotency-Key (required)
                              201 new order · 200 the SAME order again (retried key) · 409 empty cart
  GET  /orders/{order_id}   the order and its status (placed → paid / payment_failed)

Event flow:
  POST /orders → MongoDB (order, published=False) → Kafka "orders": order.placed (key = order_id)
  Kafka "payments": payment.succeeded / payment.failed → order status paid / payment_failed

Outbox: the order is saved FIRST, with published=False. We try to publish right away; if Kafka is
down the checkout still succeeds, and the relay loop publishes it later. The event_id is
"<order_id>.placed", so if both the fast path and the relay publish it, consumers see a duplicate
they can recognise (at-least-once, idempotent consumers).
"""

import asyncio
import contextlib
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError, PyMongoError

from app import db, events, logs, metrics, tracing
from app.cart_client import Cart, CartUnavailable

logs.setup("orders")
log = logging.getLogger("orders")

TOPIC_ORDERS = os.getenv("TOPIC_ORDERS", "orders")
TOPIC_PAYMENTS = os.getenv("TOPIC_PAYMENTS", "payments")
RELAY_EVERY_S = float(os.getenv("OUTBOX_RELAY_EVERY_S", "2"))
RELAY_GRACE_S = 3.0          # leave fresh orders to the fast path, so we rarely publish twice
# The gateway waits 3 s for us. Worst case inside: cart read 1.5 s + publish 0.8 s + cart clear 0.5 s.
FAST_PUBLISH_S = 0.8         # Kafka slow or down: give up quickly, the relay publishes it later

OrderId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=64,
                                       pattern=r"^[A-Za-z0-9_-]+$")]


class Checkout(BaseModel):
    cart_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


@asynccontextmanager
async def lifespan(app: FastAPI):
    metrics.start_server_from_env()
    db.connect()
    with contextlib.suppress(PyMongoError):          # Mongo down at start: /ready says so; retry on use
        await db.create_indexes()
    app.state.cart = Cart()
    app.state.producer = events.Producer()
    app.state.payments = events.Consumer(TOPIC_PAYMENTS, "orders", on_payment, app.state.producer)
    tasks = [asyncio.create_task(app.state.payments.run()), asyncio.create_task(relay_forever(app))]
    yield
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await app.state.producer.stop()
    await app.state.cart.aclose()
    await db.disconnect()


app = FastAPI(title="orders", lifespan=lifespan)
metrics.install(app)
logs.install(app)
tracing.setup("orders", app, instrument=("pymongo",))


@app.exception_handler(CartUnavailable)
async def cart_error(request: Request, exc: CartUnavailable) -> JSONResponse:
    log.warning("cart unavailable", extra={"error": str(exc)})
    return JSONResponse({"detail": "cart unavailable"}, status_code=503)


@app.exception_handler(PyMongoError)
async def mongo_error(request: Request, exc: PyMongoError) -> JSONResponse:
    log.warning("mongo error", extra={"error": f"{type(exc).__name__}: {exc}"})
    return JSONResponse({"detail": "orders database unavailable"}, status_code=503)


def public(order: dict) -> dict:
    """The order as clients see it (no outbox bookkeeping)."""
    return {"order_id": order["_id"], "cart_id": order["cart_id"], "items": order["items"],
            "total_cents": order["total_cents"], "status": order["status"],
            "created_at": order["created_at"].isoformat()}


def placed_event(order: dict) -> dict:
    return events.new_event("order.placed", {
        "order_id": order["_id"], "cart_id": order["cart_id"], "total_cents": order["total_cents"],
        "items": [{"product_id": i["product_id"], "quantity": i["quantity"]} for i in order["items"]],
    }, source="orders", event_id=f"{order['_id']}.placed")


async def publish(app: FastAPI, order: dict, timeout: float = 10.0) -> bool:
    """Try to announce the order; mark it published on success. Never raises."""
    try:
        await app.state.producer.publish(TOPIC_ORDERS, order["_id"], placed_event(order), timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - the relay retries (also on timeout)
        log.warning("order not published yet", extra={"order_id": order["_id"], "error": f"{type(exc).__name__}: {exc}"})
        return False
    await db.orders().update_one({"_id": order["_id"]}, {"$set": {"published": True}})
    return True


async def relay_once(app: FastAPI, grace_s: float = RELAY_GRACE_S) -> int:
    """Publish orders still marked published=False (oldest first). Returns how many went out."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=grace_s)
    sent = 0
    async for order in db.orders().find({"published": False, "created_at": {"$lt": cutoff}}).sort("created_at", 1).limit(100):
        if not await publish(app, order):
            break                                            # Kafka still down: try again next round
        sent += 1
    if sent:
        log.info("outbox relay published orders", extra={"count": sent})
    return sent


async def relay_forever(app: FastAPI) -> None:
    while True:
        with contextlib.suppress(Exception):
            await relay_once(app)
        await asyncio.sleep(RELAY_EVERY_S)


async def on_payment(event: dict) -> None:
    """payments → order status. Idempotent: only a 'placed' order changes, so a replay is a no-op."""
    status = {"payment.succeeded": "paid", "payment.failed": "payment_failed"}.get(event["type"])
    if status is None:
        return
    await db.orders().update_one({"_id": event["data"]["order_id"], "status": "placed"}, {"$set": {"status": status}})


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> JSONResponse:
    try:
        await db.ping()
        return JSONResponse({"status": "ready", "mongo": "ok"})
    except PyMongoError:
        return JSONResponse({"status": "not ready", "mongo": "unreachable"}, status_code=503)


@app.get("/status")
async def status(request: Request) -> dict:
    unpublished = await db.orders().count_documents({"published": False})
    return {"kafka_consumer_connected": request.app.state.payments.connected, "unpublished_orders": unpublished}


@app.post("/orders", status_code=201)
async def checkout(body: Checkout, request: Request, idempotency_key: IdempotencyKey) -> JSONResponse:
    existing = await db.orders().find_one({"idempotency_key": idempotency_key})
    if existing:                                             # a retry: same answer, no new order
        return JSONResponse(public(existing), status_code=200, headers={"Idempotent-Replayed": "true"})
    cart = await request.app.state.cart.get(body.cart_id)
    if not cart.get("items"):
        raise HTTPException(status_code=409, detail="cart is empty")
    order = {
        "_id": uuid.uuid4().hex, "idempotency_key": idempotency_key, "cart_id": body.cart_id,
        "items": [{k: i[k] for k in ("product_id", "name", "quantity", "price_cents", "line_total_cents")}
                  for i in cart["items"]],
        "total_cents": cart["total_cents"], "status": "placed",
        "created_at": datetime.now(timezone.utc), "published": False,
    }
    try:
        await db.orders().insert_one(order)
    except DuplicateKeyError:                                # two retries raced: the other one won
        existing = await db.orders().find_one({"idempotency_key": idempotency_key})
        return JSONResponse(public(existing), status_code=200, headers={"Idempotent-Replayed": "true"})
    log.info("order placed", extra={"order_id": order["_id"], "total_cents": order["total_cents"],
                                    "item_count": len(order["items"])})
    await publish(request.app, order, timeout=FAST_PUBLISH_S)
    try:
        await request.app.state.cart.clear(body.cart_id)
    except CartUnavailable as exc:
        log.warning("cart not emptied after checkout", extra={"order_id": order["_id"], "error": str(exc)})
    return JSONResponse(public(order), status_code=201)


@app.get("/orders/{order_id}")
async def get_order(order_id: OrderId) -> dict:
    order = await db.orders().find_one({"_id": order_id})
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    return public(order)
