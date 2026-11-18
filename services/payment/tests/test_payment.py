"""payment charges each order once, however often order.placed arrives. REAL MongoDB (payment_test)."""

import asyncio
import os

import pytest
from pymongo import AsyncMongoClient, MongoClient

os.environ["MONGO_DB"] = "payment_test"
from app import main  # noqa: E402

URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")


class FakeProducer:
    def __init__(self):
        self.sent = []

    async def publish(self, topic, key, event):
        self.sent.append((topic, key, event))


def placed(order_id: str, total: int) -> dict:
    return {"event_id": f"{order_id}.placed", "type": "order.placed",
            "data": {"order_id": order_id, "total_cents": total, "items": []}}


@pytest.fixture(autouse=True)
def clean():
    with MongoClient(URL, serverSelectionTimeoutMS=2000) as m:
        m["payment_test"]["payments"].delete_many({})


def run(*events_):
    async def go():
        main._client = AsyncMongoClient(URL, serverSelectionTimeoutMS=2000)
        producer = FakeProducer()
        try:
            for e in events_:
                await main.on_order(e, producer)
        finally:
            await main._client.close()
        return producer.sent
    return asyncio.run(go())


def test_a_replayed_order_is_charged_once_and_the_result_published_again():
    order = "a" * 32
    sent = run(placed(order, 2500), placed(order, 2500))
    with MongoClient(URL) as m:
        assert m["payment_test"]["payments"].count_documents({}) == 1
    assert [s[2]["event_id"] for s in sent] == [f"{order}.payment"] * 2        # same id: notifier dedups
    assert sent[0][2]["type"] == sent[1][2]["type"] == "payment.succeeded"
    assert sent[0][1] == order                                                   # keyed by order id


def test_mock_rules_are_deterministic():
    assert main.decide("a" * 32, 10_000_001) == ("failed", "amount over limit")
    declined = [f"{i:032x}" for i in range(400) if main.decide(f"{i:032x}", 100)[0] == "failed"]
    assert 5 <= len(declined) <= 40                                              # about 1 in 20
    assert all(main.decide(o, 100) == ("failed", "card declined") for o in declined)


def test_other_event_types_are_ignored():
    assert run({"event_id": "x", "type": "order.cancelled", "data": {}}) == []
