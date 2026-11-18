"""payment: a MOCK payment service (step 5.2). Charges each order exactly once, announces the result.

  Kafka "orders" (group "payment"): order.placed
      → charge (mock) → MongoDB payment.payments {_id: order_id, ...}   ← _id = order_id: ONE charge per order
      → Kafka "payments": payment.succeeded / payment.failed (key = order_id, event_id "<order_id>.payment")

Endpoints: GET /health (liveness) · GET /ready (MongoDB reachable?) · GET /payments/{order_id}

Idempotency: the payment record's _id IS the order id, so a replayed order.placed hits a duplicate key
instead of charging again (a real provider gets the order id as its idempotency key). On a duplicate we
publish the STORED result again: the first attempt may have crashed after charging but before
publishing, and the notifier ignores an event_id it has already seen.

Mock rules (deterministic, so tests and replays give the same answer):
  total above PAYMENT_LIMIT_CENTS (default 10000000 = $100,000; seeded products average ~$5,000)
                                                            → declined, "amount over limit"
  1 order in 20 (by order id)                               → declined, "card declined"
  otherwise                                                 → succeeded
"""

import asyncio
import contextlib
import hashlib
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from prometheus_client import Counter
from pymongo import AsyncMongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from app import events, logs, metrics, tracing

logs.setup("payment")
log = logging.getLogger("payment")

TOPIC_ORDERS = os.getenv("TOPIC_ORDERS", "orders")
TOPIC_PAYMENTS = os.getenv("TOPIC_PAYMENTS", "payments")
LIMIT_CENTS = int(os.getenv("PAYMENT_LIMIT_CENTS", "10000000"))

CHARGES = Counter("payments_total", "Payment attempts by result (duplicates are not charged again)", ["result"])

_client: AsyncMongoClient | None = None


def payments():
    assert _client is not None
    return _client[os.getenv("MONGO_DB", "payment")]["payments"]


def decide(order_id: str, total_cents: int) -> tuple[str, str | None]:
    if total_cents > LIMIT_CENTS:
        return "failed", "amount over limit"
    if int(hashlib.sha256(order_id.encode()).hexdigest(), 16) % 20 == 0:
        return "failed", "card declined"
    return "succeeded", None


def result_event(doc: dict) -> dict:
    return events.new_event(f"payment.{doc['status']}", {
        "order_id": doc["_id"], "amount_cents": doc["amount_cents"], "reason": doc["reason"],
    }, source="payment", event_id=f"{doc['_id']}.payment")


async def on_order(event: dict, producer: events.Producer) -> None:
    if event["type"] != "order.placed":
        return
    order_id, total = event["data"]["order_id"], int(event["data"]["total_cents"])
    status, reason = decide(order_id, total)
    doc = {"_id": order_id, "amount_cents": total, "status": status, "reason": reason,
           "order_event_id": event["event_id"], "charged_at": datetime.now(timezone.utc)}
    try:
        await payments().insert_one(doc)
        CHARGES.labels(status).inc()
        log.info("payment processed", extra={"order_id": order_id, "result": status, "amount_cents": total})
    except DuplicateKeyError:
        doc = await payments().find_one({"_id": order_id})       # already charged: never charge twice
        CHARGES.labels("duplicate").inc()
        log.info("payment already processed", extra={"order_id": order_id, "result": doc["status"]})
    await producer.publish(TOPIC_PAYMENTS, order_id, result_event(doc))


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _client
    metrics.start_server_from_env()
    _client = AsyncMongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=2000)
    app.state.producer = events.Producer()
    app.state.consumer = events.Consumer(TOPIC_ORDERS, "payment",
                                         lambda e: on_order(e, app.state.producer), app.state.producer)
    task = asyncio.create_task(app.state.consumer.run())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await app.state.producer.stop()
    await _client.close()


app = FastAPI(title="payment", lifespan=lifespan)
metrics.install(app)
logs.install(app)
tracing.setup("payment", app, instrument=("pymongo",))


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
async def ready(request: Request) -> JSONResponse:
    try:
        await _client.admin.command("ping")
    except PyMongoError:
        return JSONResponse({"status": "not ready", "mongo": "unreachable"}, status_code=503)
    return JSONResponse({"status": "ready", "mongo": "ok", "kafka_consumer_connected": request.app.state.consumer.connected})


@app.get("/payments/{order_id}")
async def get_payment(order_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]) -> dict:
    doc = await payments().find_one({"_id": order_id})
    if doc is None:
        raise HTTPException(status_code=404, detail="no payment for this order")
    return {"order_id": doc["_id"], "status": doc["status"], "reason": doc["reason"], "amount_cents": doc["amount_cents"]}
