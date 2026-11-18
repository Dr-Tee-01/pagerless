from app.main import app, get_limiter
from app.ratelimit import RateLimiter

from tests.conftest import TEST_REDIS

ALICE = {"X-User-Id": "alice"}


# ── routing ──────────────────────────────────────────────────────────────────

def test_ops_endpoints(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    assert client.get("/status").json() == {"catalog": "ready", "cart": "ready", "rate_limiter_redis": "ok"}


def test_products_go_to_catalog_with_query_params(client):
    body = client.get("/api/products", params={"category": "books", "limit": "5"}).json()
    assert body["upstream"] == "localhost" and body["path"] == "/products"
    assert body["params"] == {"category": "books", "limit": "5"}


def test_upstream_status_codes_pass_through(client):
    assert client.get("/api/products/missing").status_code == 404


def test_product_writes_are_not_exposed(client):
    assert client.post("/api/products", json={"name": "x"}).status_code == 405
    assert client.delete("/api/products/abc").status_code == 405


def test_cart_routes_use_the_callers_own_cart(client):
    assert client.get("/api/cart", headers=ALICE).json()["path"] == "/carts/alice"
    body = client.post("/api/cart/items", headers=ALICE, json={"product_id": "p1", "quantity": 2}).json()
    assert (body["method"], body["path"], body["body"]) == ("POST", "/carts/alice/items", {"product_id": "p1", "quantity": 2})
    body = client.put("/api/cart/items/p1", headers=ALICE, json={"quantity": 0}).json()
    assert (body["method"], body["path"]) == ("PUT", "/carts/alice/items/p1")
    assert client.delete("/api/cart/items/p1", headers=ALICE).json()["path"] == "/carts/alice/items/p1"
    assert client.delete("/api/cart", headers=ALICE).json()["path"] == "/carts/alice"


def test_cart_requires_a_valid_user(client):
    assert client.get("/api/cart").status_code == 401
    assert client.get("/api/cart", headers={"X-User-Id": "../../carts/bob"}).status_code == 400


# ── request ids ──────────────────────────────────────────────────────────────

def test_request_id_is_created_and_forwarded(client):
    response = client.get("/api/categories")
    rid = response.headers["X-Request-ID"]
    assert len(rid) == 16
    assert response.json()["request_id"] == rid  # the upstream received the same id


def test_callers_request_id_is_kept(client):
    response = client.get("/api/categories", headers={"X-Request-ID": "trace-me-123"})
    assert response.headers["X-Request-ID"] == "trace-me-123"
    assert response.json()["request_id"] == "trace-me-123"


# ── upstream failures ────────────────────────────────────────────────────────

def test_unreachable_upstream_is_502(client):
    response = client.get("/api/products/boom-connect")
    assert response.status_code == 502
    assert response.json() == {"detail": "catalog unreachable"}


def test_slow_upstream_is_504(client):
    response = client.get("/api/products/boom-timeout")
    assert response.status_code == 504
    assert response.json() == {"detail": "catalog timed out"}


def test_upstream_503_passes_through(client):
    assert client.get("/api/products/boom-503").status_code == 503


# ── rate limiting ────────────────────────────────────────────────────────────

def test_rate_limit_headers(client):
    response = client.get("/api/categories", headers=ALICE)
    assert response.headers["X-RateLimit-Limit"] == "100"
    assert response.headers["X-RateLimit-Remaining"] == "99"


def test_rate_limit_returns_429_when_bucket_is_empty(client):
    app.dependency_overrides[get_limiter] = lambda: RateLimiter(url=TEST_REDIS, capacity=3, refill_per_sec=0.1)
    codes = [client.get("/api/categories", headers=ALICE).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    blocked = client.get("/api/categories", headers=ALICE)
    assert blocked.headers["Retry-After"] == "10"  # 1 token at 0.1/s = 10 s
    assert blocked.json() == {"detail": "rate limit exceeded"}


def test_each_user_has_their_own_bucket(client):
    app.dependency_overrides[get_limiter] = lambda: RateLimiter(url=TEST_REDIS, capacity=1, refill_per_sec=0.1)
    assert client.get("/api/categories", headers=ALICE).status_code == 200
    assert client.get("/api/categories", headers=ALICE).status_code == 429
    assert client.get("/api/categories", headers={"X-User-Id": "bob"}).status_code == 200


def test_rate_limiter_fails_open_when_redis_is_down(client):
    app.dependency_overrides[get_limiter] = lambda: RateLimiter(url="redis://localhost:1/0", capacity=1, refill_per_sec=0.1)
    codes = [client.get("/api/categories", headers=ALICE).status_code for _ in range(3)]
    assert codes == [200, 200, 200]  # no limiting, but the shop stays up
    assert "X-RateLimit-Remaining" not in client.get("/api/categories", headers=ALICE).headers


def test_checkout_sends_the_callers_cart_and_the_idempotency_key_to_orders(client, network):
    body = client.post("/api/checkout", headers={**ALICE, "Idempotency-Key": "k-12345678"}).json()
    assert (body["method"], body["path"], body["body"]) == ("POST", "/orders", {"cart_id": "alice"})
    assert network.requests[-1].headers["idempotency-key"] == "k-12345678"


def test_checkout_without_an_idempotency_key_is_refused(client, network):
    assert client.post("/api/checkout", headers=ALICE).status_code == 400
    assert network.requests == []                                  # never reached orders


def test_you_can_only_see_your_own_orders(client):
    assert client.get("/api/orders/abc", headers=ALICE).json()["cart_id"] == "alice"
    assert client.get("/api/orders/abc", headers={"X-User-Id": "bob"}).status_code == 404
