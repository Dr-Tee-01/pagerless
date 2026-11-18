"""Shared test setup: REAL MongoDB and Kafka (docker compose up -d mongo kafka), but their own
database (orders_test) and their own, freshly made topics, so tests never touch the shop's data."""

import asyncio
import json
import os
import uuid

RUN = uuid.uuid4().hex[:8]
os.environ["MONGO_DB"] = "orders_test"
os.environ["TOPIC_ORDERS"] = f"test-orders-{RUN}"
os.environ["TOPIC_PAYMENTS"] = f"test-payments-{RUN}"
os.environ["TOPIC_DEAD_LETTERS"] = f"test-dead-letters-{RUN}"
os.environ["OUTBOX_RELAY_EVERY_S"] = "3600"          # tests run the relay themselves

import pytest
from aiokafka import AIOKafkaConsumer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from fastapi.testclient import TestClient
from pymongo import MongoClient

from app import events
from app.cart_client import CartUnavailable
from app.main import app

TOPICS = [os.environ[k] for k in ("TOPIC_ORDERS", "TOPIC_PAYMENTS", "TOPIC_DEAD_LETTERS")]


async def _create_topics() -> None:
    admin = AIOKafkaAdminClient(bootstrap_servers=events.bootstrap())
    await admin.start()
    try:
        await admin.create_topics([NewTopic(t, num_partitions=3, replication_factor=1) for t in TOPICS])
    finally:
        await admin.close()


async def _delete_topics() -> None:
    admin = AIOKafkaAdminClient(bootstrap_servers=events.bootstrap())
    await admin.start()
    try:
        await admin.delete_topics(TOPICS)
    finally:
        await admin.close()


async def _read_all(topic: str, wait_ms: int = 3000) -> list:
    """Every record in `topic` (a fresh group, from the beginning)."""
    c = AIOKafkaConsumer(topic, bootstrap_servers=events.bootstrap(), group_id=f"reader-{uuid.uuid4().hex}",
                         auto_offset_reset="earliest", enable_auto_commit=False)
    await c.start()
    out = []
    try:
        while True:
            batch = await c.getmany(timeout_ms=wait_ms)
            if not batch:
                return out
            for records in batch.values():
                out += [(r.key.decode(), json.loads(r.value), dict(r.headers or [])) for r in records]
    finally:
        await c.stop()


def read_topic(topic: str) -> list:
    return asyncio.run(_read_all(topic))


class FakeCart:
    """Stands in for the cart service."""

    def __init__(self) -> None:
        self.carts: dict[str, list] = {}
        self.cleared: list[str] = []
        self.down = False

    async def get(self, cart_id: str) -> dict:
        if self.down:
            raise CartUnavailable("ConnectError: connection refused")
        items = self.carts.get(cart_id, [])
        return {"cart_id": cart_id, "items": items, "total_cents": sum(i["line_total_cents"] for i in items)}

    async def clear(self, cart_id: str) -> None:
        self.cleared.append(cart_id)

    async def aclose(self) -> None:
        pass


@pytest.fixture(scope="session", autouse=True)
def topics():
    asyncio.run(_create_topics())
    yield
    asyncio.run(_delete_topics())


@pytest.fixture(scope="session")
def client(topics):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def cart(client):
    fake = FakeCart()
    client.app.state.cart = fake
    return fake


@pytest.fixture(autouse=True)
def clean_orders():
    with MongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=2000) as m:
        m["orders_test"]["orders"].delete_many({})
    yield
