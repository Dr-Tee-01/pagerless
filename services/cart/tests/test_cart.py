import asyncio
import os
import time

import redis.asyncio as aioredis

from app import store


def add(client, cart="c1", product="p-kettle", quantity=1):
    return client.post(f"/carts/{cart}/items", json={"product_id": product, "quantity": quantity})


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready", "redis": "ok"}


def test_empty_cart(client):
    cart = client.get("/carts/c1").json()
    assert cart == {"cart_id": "c1", "items": [], "item_count": 0, "total_cents": 0, "expires_in_seconds": None}


def test_add_item_computes_totals_and_sets_ttl(client):
    response = add(client, quantity=2)
    assert response.status_code == 201
    cart = response.json()
    assert cart["items"] == [{
        "product_id": "p-kettle", "name": "Steel Kettle", "price_cents": 129900,
        "quantity": 2, "line_total_cents": 259800,
    }]
    assert cart["total_cents"] == 259800
    assert 86390 <= cart["expires_in_seconds"] <= 86400  # default TTL: 1 day


def test_adding_same_product_twice_increments(client):
    add(client, quantity=2)
    cart = add(client, quantity=3).json()
    assert cart["items"][0]["quantity"] == 5


def test_two_products(client):
    add(client, product="p-kettle")
    cart = add(client, product="p-mug", quantity=2).json()
    assert cart["item_count"] == 3
    assert cart["total_cents"] == 129900 + 2 * 49900


def test_unknown_product_is_404(client):
    assert add(client, product="nope").status_code == 404


def test_cannot_exceed_stock(client):
    assert add(client, product="p-mug", quantity=2).status_code == 201
    response = add(client, product="p-mug", quantity=2)  # 2 + 2 > stock of 3
    assert response.status_code == 409
    assert "3 in stock" in response.json()["detail"]


def test_validation(client):
    assert add(client, quantity=0).status_code == 422
    assert add(client, quantity=100).status_code == 422
    assert client.get("/carts/bad id!").status_code == 422  # cart id must be letters/digits/_/-


def test_set_quantity_and_zero_removes(client):
    add(client)
    assert client.put("/carts/c1/items/p-kettle", json={"quantity": 4}).json()["items"][0]["quantity"] == 4
    assert client.put("/carts/c1/items/p-kettle", json={"quantity": 0}).json()["items"] == []
    assert client.put("/carts/c1/items/p-kettle", json={"quantity": 1}).status_code == 404  # no longer in cart


def test_remove_item(client):
    add(client, product="p-kettle")
    add(client, product="p-mug")
    cart = client.delete("/carts/c1/items/p-kettle").json()
    assert [i["product_id"] for i in cart["items"]] == ["p-mug"]
    assert client.delete("/carts/c1/items/p-kettle").status_code == 404


def test_clear_cart(client):
    add(client)
    assert client.delete("/carts/c1").status_code == 204
    assert client.get("/carts/c1").json()["items"] == []


def test_carts_are_separate(client):
    add(client, cart="alice")
    assert client.get("/carts/bob").json()["items"] == []


def test_catalog_down_blocks_adding_but_not_viewing(client, catalog):
    add(client)
    catalog.down = True
    response = add(client, product="p-mug")
    assert response.status_code == 503
    assert response.json() == {"detail": "catalog unavailable"}
    assert client.get("/carts/c1").json()["item_count"] == 1  # graceful degradation


def test_concurrent_adds_never_exceed_stock():
    """Regression test for the check-then-act race found in journal 005:
    20 simultaneous 'add 1' calls with stock 5 used to put 6 in the cart."""

    async def race() -> list:
        r = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)
        try:
            args = ("cart:race:qty", "cart:race:products", "p-mug", 1, 5, '{"name":"m","price_cents":1}', 60)
            results = await asyncio.gather(*[r.eval(store.ADD_IF_IN_STOCK, 2, *args) for _ in range(20)])
            final = await r.hget("cart:race:qty", "p-mug")
            return [results, final]
        finally:
            await r.aclose()

    results, final = asyncio.run(race())
    assert sorted(results) == [-1] * 15 + [1, 2, 3, 4, 5]  # 5 accepted (in order), 15 refused
    assert final == "5"


def test_cart_expires_after_ttl(client, monkeypatch):
    monkeypatch.setenv("CART_TTL_SECONDS", "1")
    add(client)
    assert client.get("/carts/c1").json()["item_count"] == 1
    time.sleep(1.5)
    assert client.get("/carts/c1").json()["items"] == []  # Redis deleted it by itself


def test_redis_worst_case_wait_fits_inside_the_gateways_budget():
    """Journal 013: cart's total time on an unreachable Redis must stay well below the gateway's 3 s
    timeout for cart, so cart answers its own 503 (naming Redis) before the gateway gives up with 504."""
    store.connect()
    kwargs = store._r().connection_pool.connection_kwargs
    attempts = kwargs["retry"]._retries + 1
    worst_case = attempts * max(kwargs["socket_connect_timeout"], kwargs["socket_timeout"]) + 0.5  # + backoff margin
    assert worst_case < 3.0, f"cart could wait ~{worst_case:.1f} s for Redis; the gateway only waits 3 s"
