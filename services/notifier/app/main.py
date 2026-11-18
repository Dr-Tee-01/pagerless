"""notifier: tells the customer what happened to their payment (step 5.2). Sends each notification once.

  Kafka "payments" (group "notifier"): payment.succeeded / payment.failed
      → MongoDB notifier.notifications {_id: event_id, ...}   ← _id = event_id: a replayed event is skipped
      → "send" it (a log line; a real one would email or push)

Endpoints: GET /health (liveness) · GET /ready (MongoDB reachable?) · GET /notifications?order_id=...

Idempotency: we record the notification BEFORE sending, keyed by the event id. If the record already
exists, this event was handled before (a replay or a duplicate publish) and nothing is sent again.
(Record-then-send can lose a notification if we crash in between; send-then-record can send it
twice. We chose to risk a rare missing email over sending duplicates: a product decision.)
"""

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from prometheus_client import Counter
from pymongo import ASCENDING, AsyncMongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from app import events, logs, metrics, tracing

logs.setup("notifier")
log = logging.getLogger("notifier")

TOPIC_PAYMENTS = os.getenv("TOPIC_PAYMENTS", "payments")
MESSAGES = {
    "payment.succeeded": "Your order is confirmed: payment received.",
    "payment.failed": "We couldn't take payment for your order: {reason}.",
}

SENT = Counter("notifications_total", "Notifications by outcome (duplicate = recognised and not sent)", ["outcome"])

_client: AsyncMongoClient | None = None


def notifications():
    assert _client is not None
    return _client[os.getenv("MONGO_DB", "notifier")]["notifications"]


async def on_payment(event: dict) -> None:
    template = MESSAGES.get(event["type"])
    if template is None:
        return
    data = event["data"]
    doc = {"_id": event["event_id"], "order_id": data["order_id"], "kind": event["type"],
           "message": template.format(reason=data.get("reason") or "unknown reason"),
           "sent_at": datetime.now(timezone.utc)}
    try:
        await notifications().insert_one(doc)
    except DuplicateKeyError:
        SENT.labels("duplicate").inc()
        log.info("notification already sent", extra={"order_id": data["order_id"], "event_id": event["event_id"]})
        return
    SENT.labels("sent").inc()
    log.info("notification sent", extra={"order_id": data["order_id"], "kind": event["type"]})


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _client
    metrics.start_server_from_env()
    _client = AsyncMongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=2000)
    with contextlib.suppress(PyMongoError):
        await notifications().create_index([("order_id", ASCENDING)], name="order_id")
    app.state.producer = events.Producer()                     # only for dead letters
    app.state.consumer = events.Consumer(TOPIC_PAYMENTS, "notifier", on_payment, app.state.producer)
    task = asyncio.create_task(app.state.consumer.run())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await app.state.producer.stop()
    await _client.close()


app = FastAPI(title="notifier", lifespan=lifespan)
metrics.install(app)
logs.install(app)
tracing.setup("notifier", app, instrument=("pymongo",))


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


@app.get("/notifications")
async def list_notifications(order_id: Annotated[str, Query(pattern=r"^[0-9a-f]{32}$")]) -> list[dict]:
    return [{"event_id": d["_id"], "kind": d["kind"], "message": d["message"], "sent_at": d["sent_at"].isoformat()}
            async for d in notifications().find({"order_id": order_id}).sort("sent_at", 1)]
