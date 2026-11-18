"""Shared test setup.

- Upstreams (catalog, cart) are FAKED with httpx2.MockTransport: a pretend network whose
  answers we control, including connection-refused and timeouts.
- Rate limiting uses the REAL Redis, database 14 (emptied before each test).
  Requires Redis: docker compose up -d redis
"""

import json

import httpx2
import pytest
import redis
from fastapi.testclient import TestClient

from app.main import app, get_limiter, get_upstreams
from app.ratelimit import RateLimiter
from app.upstreams import Upstreams

TEST_REDIS = "redis://localhost:6379/14"


class FakeNetwork:
    """Plays catalog and cart. Records every request it receives."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        path = request.url.path
        if "boom-connect" in path:
            raise httpx2.ConnectError("connection refused", request=request)
        if "boom-timeout" in path:
            raise httpx2.ReadTimeout("too slow", request=request)
        if "boom-503" in path:
            return httpx2.Response(503, json={"detail": "database unavailable"})
        if path == "/ready":
            return httpx2.Response(200, json={"status": "ready"})
        if path.startswith("/orders/"):                      # an order that belongs to alice
            return httpx2.Response(200, json={"order_id": path.rsplit("/", 1)[1], "cart_id": "alice"})
        if path == "/products/missing":
            return httpx2.Response(404, json={"detail": "product not found"})
        # Default: echo what arrived, so tests can check what the gateway forwarded.
        body = json.loads(request.content) if request.content else None
        return httpx2.Response(200, json={
            "upstream": request.url.host, "method": request.method, "path": path,
            "params": dict(request.url.params), "body": body,
            "request_id": request.headers.get("x-request-id"),
        })


@pytest.fixture(autouse=True)
def clean_redis():
    redis.Redis.from_url(TEST_REDIS).flushdb()
    yield


@pytest.fixture
def network() -> FakeNetwork:
    return FakeNetwork()


@pytest.fixture
def limiter() -> RateLimiter:
    return RateLimiter(url=TEST_REDIS, capacity=100, refill_per_sec=100)  # generous by default


@pytest.fixture
def client(network, limiter):
    upstreams = Upstreams(transport=httpx2.MockTransport(network.handler))
    app.dependency_overrides[get_upstreams] = lambda: upstreams
    app.dependency_overrides[get_limiter] = lambda: limiter
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
