from prometheus_client import REGISTRY

from app.main import app, get_limiter
from app.ratelimit import RateLimiter
from tests.conftest import TEST_REDIS

ALICE = {"X-User-Id": "alice"}


def sample(name: str, labels: dict) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0


def test_requests_counted_with_route_template(client):
    labels = {"method": "GET", "route": "/api/products/{product_id}", "status": "404"}
    before = sample("http_requests_total", labels)
    client.get("/api/products/missing")
    assert sample("http_requests_total", labels) == before + 1


def test_upstream_outcomes(client):
    def ups(outcome):
        return sample("upstream_requests_total", {"upstream": "catalog", "outcome": outcome})

    ok, unreachable, timeout = ups("2xx"), ups("unreachable"), ups("timeout")
    client.get("/api/categories")
    client.get("/api/products/boom-connect")
    client.get("/api/products/boom-timeout")
    assert (ups("2xx"), ups("unreachable"), ups("timeout")) == (ok + 1, unreachable + 1, timeout + 1)


def test_rate_limit_decisions(client):
    app.dependency_overrides[get_limiter] = lambda: RateLimiter(url=TEST_REDIS, capacity=1, refill_per_sec=0.1)
    allowed = sample("ratelimit_decisions_total", {"outcome": "allowed"})
    limited = sample("ratelimit_decisions_total", {"outcome": "limited"})
    client.get("/api/categories", headers=ALICE)
    client.get("/api/categories", headers=ALICE)
    assert sample("ratelimit_decisions_total", {"outcome": "allowed"}) == allowed + 1
    assert sample("ratelimit_decisions_total", {"outcome": "limited"}) == limited + 1
