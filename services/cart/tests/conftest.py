"""Shared test setup.

- Real Redis (the shop-redis container), but database 15, emptied before each test,
  so the app's database 0 is never touched.  Requires Redis: docker compose up -d redis
- A FAKE catalog, swapped in with FastAPI's dependency_overrides, so cart's logic is
  tested on its own, including "what if catalog is down?".
"""

import os

os.environ["REDIS_URL"] = "redis://localhost:6379/15"  # must be set before the app reads it

import pytest
import redis
from fastapi.testclient import TestClient

from app.catalog_client import CatalogUnavailable
from app.main import app, get_catalog

PRODUCTS = {
    "p-kettle": {"id": "p-kettle", "name": "Steel Kettle", "price_cents": 129900, "stock": 10},
    "p-mug": {"id": "p-mug", "name": "Pagerless Mug", "price_cents": 49900, "stock": 3},
}


class FakeCatalog:
    def __init__(self) -> None:
        self.down = False

    async def get_product(self, product_id: str) -> dict | None:
        if self.down:
            raise CatalogUnavailable("fake catalog is down")
        return PRODUCTS.get(product_id)


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog()


@pytest.fixture
def client(catalog):
    app.dependency_overrides[get_catalog] = lambda: catalog
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def clean_redis():
    redis.Redis.from_url(os.environ["REDIS_URL"]).flushdb()  # empties database 15 only
    yield
