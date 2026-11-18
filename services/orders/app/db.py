"""MongoDB for orders (database "orders" by default; tests use "orders_test").

orders collection, one document per order:
  {_id: order_id, idempotency_key, cart_id, items: [...], total_cents, status, created_at,
   published: bool}            ← published=False means "order.placed still has to go to Kafka" (outbox)
Indexes:
  idempotency_key UNIQUE       → the same checkout retried can never create a second order
  published + created_at       → the outbox relay finds unpublished orders quickly
"""

import os

from pymongo import ASCENDING, AsyncMongoClient, IndexModel
from pymongo.asynchronous.collection import AsyncCollection

ORDER_INDEXES = [
    IndexModel([("idempotency_key", ASCENDING)], name="idempotency_key", unique=True),
    IndexModel([("published", ASCENDING), ("created_at", ASCENDING)], name="outbox"),
]

_client: AsyncMongoClient | None = None


def connect() -> None:
    global _client
    _client = AsyncMongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=2000)


async def disconnect() -> None:
    if _client is not None:
        await _client.close()


def orders() -> AsyncCollection:
    assert _client is not None, "connect() was not called"
    return _client[os.getenv("MONGO_DB", "orders")]["orders"]


async def create_indexes() -> None:
    await orders().create_indexes(ORDER_INDEXES)


async def ping() -> None:
    assert _client is not None
    await _client.admin.command("ping")
