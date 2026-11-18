"""notifier sends one notification per payment event, however often it arrives. REAL MongoDB (notifier_test)."""

import asyncio
import os

import pytest
from pymongo import AsyncMongoClient, MongoClient

os.environ["MONGO_DB"] = "notifier_test"
from app import main  # noqa: E402

URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
ORDER = "b" * 32


@pytest.fixture(autouse=True)
def clean():
    with MongoClient(URL, serverSelectionTimeoutMS=2000) as m:
        m["notifier_test"]["notifications"].delete_many({})


def run(*events_):
    async def go():
        main._client = AsyncMongoClient(URL, serverSelectionTimeoutMS=2000)
        try:
            for e in events_:
                await main.on_payment(e)
        finally:
            await main._client.close()
    asyncio.run(go())


def stored():
    with MongoClient(URL) as m:
        return list(m["notifier_test"]["notifications"].find({"order_id": ORDER}))


def test_a_duplicate_payment_event_sends_nothing_new():
    e = {"event_id": f"{ORDER}.payment", "type": "payment.succeeded", "data": {"order_id": ORDER, "reason": None}}
    run(e, e, e)
    [n] = stored()
    assert n["message"] == "Your order is confirmed: payment received."


def test_a_failed_payment_says_why():
    run({"event_id": f"{ORDER}.payment", "type": "payment.failed", "data": {"order_id": ORDER, "reason": "card declined"}})
    assert stored()[0]["message"] == "We couldn't take payment for your order: card declined."
