"""Checkout, idempotency, the outbox, and payment results updating the order."""

import os

import pytest
from pymongo import MongoClient

from app import main
from tests.conftest import read_topic

ITEM = {"product_id": "p1", "name": "Mug", "quantity": 2, "price_cents": 1250, "line_total_cents": 2500}
KEY = {"Idempotency-Key": "checkout-0001"}


def mongo_orders():
    return MongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"))["orders_test"]["orders"]


def placed_events(order_id: str) -> list:
    return [e for key, e, _ in read_topic(os.environ["TOPIC_ORDERS"]) if key == order_id]


def test_checkout_creates_an_order_and_announces_it(client, cart):
    cart.carts["priya"] = [ITEM]
    r = client.post("/orders", json={"cart_id": "priya"}, headers=KEY)
    assert r.status_code == 201
    order = r.json()
    assert order["total_cents"] == 2500 and order["status"] == "placed" and order["items"][0]["name"] == "Mug"
    assert mongo_orders().find_one({"_id": order["order_id"]})["published"] is True
    [event] = placed_events(order["order_id"])
    assert event["type"] == "order.placed" and event["event_id"] == f"{order['order_id']}.placed"
    assert event["data"]["total_cents"] == 2500
    assert cart.cleared == ["priya"]


def test_the_trace_travels_with_the_event(client, cart):
    cart.carts["trace"] = [ITEM]
    order = client.post("/orders", json={"cart_id": "trace"}, headers={"Idempotency-Key": "trace-0001"}).json()
    [(_, _, headers)] = [r for r in read_topic(os.environ["TOPIC_ORDERS"]) if r[0] == order["order_id"]]
    assert headers["traceparent"].startswith(b"00-")             # W3C trace context, as for HTTP


def test_a_retried_checkout_returns_the_same_order(client, cart):
    cart.carts["priya"] = [ITEM]
    first = client.post("/orders", json={"cart_id": "priya"}, headers=KEY)
    again = client.post("/orders", json={"cart_id": "priya"}, headers=KEY)
    assert first.status_code == 201 and again.status_code == 200
    assert again.headers["Idempotent-Replayed"] == "true"
    assert again.json()["order_id"] == first.json()["order_id"]
    assert mongo_orders().count_documents({}) == 1
    assert len(placed_events(first.json()["order_id"])) == 1


def test_checkout_needs_an_idempotency_key_and_a_full_cart(client, cart):
    assert client.post("/orders", json={"cart_id": "priya"}).status_code == 422
    assert client.post("/orders", json={"cart_id": "nobody"}, headers=KEY).status_code == 409


def test_cart_down_is_a_clear_503(client, cart):
    cart.down = True
    r = client.post("/orders", json={"cart_id": "priya"}, headers=KEY)
    assert r.status_code == 503 and r.json() == {"detail": "cart unavailable"}


def test_kafka_down_still_takes_the_order_and_the_relay_publishes_it_later(client, cart, monkeypatch):
    cart.carts["priya"] = [ITEM]

    async def kafka_down(*args, **kwargs):
        raise ConnectionError("kafka unreachable")

    monkeypatch.setattr(client.app.state.producer, "publish", kafka_down)
    r = client.post("/orders", json={"cart_id": "priya"}, headers=KEY)
    assert r.status_code == 201                                  # the customer isn't affected
    order_id = r.json()["order_id"]
    assert mongo_orders().find_one({"_id": order_id})["published"] is False
    assert client.get("/status").json()["unpublished_orders"] == 1
    assert client.portal.call(main.relay_once, client.app, 0) == 0   # still down: nothing sent, no crash

    monkeypatch.undo()                                           # Kafka is back
    assert client.portal.call(main.relay_once, client.app, 0) == 1
    assert mongo_orders().find_one({"_id": order_id})["published"] is True
    assert len(placed_events(order_id)) == 1


@pytest.mark.parametrize("kind,status", [("payment.succeeded", "paid"), ("payment.failed", "payment_failed")])
def test_payment_results_update_the_order_once(client, cart, kind, status):
    cart.carts["priya"] = [ITEM]
    order_id = client.post("/orders", json={"cart_id": "priya"}, headers=KEY).json()["order_id"]
    event = {"event_id": f"{order_id}.payment", "type": kind, "data": {"order_id": order_id}}
    client.portal.call(main.on_payment, event)
    assert client.get(f"/orders/{order_id}").json()["status"] == status
    other = {**event, "type": "payment.failed" if status == "paid" else "payment.succeeded"}
    client.portal.call(main.on_payment, other)                    # a late/odd event can't flip it back
    assert client.get(f"/orders/{order_id}").json()["status"] == status


def test_unknown_order_is_404(client):
    assert client.get("/orders/" + "0" * 32).status_code == 404
