"""Shared test setup (pytest loads conftest.py automatically).

These are integration tests: they use the REAL MongoDB container, but a separate
database ("catalog_test"), so they never touch the seeded "shop" data.
Requires the shop-mongo container to be running (see docs/journal/004).
"""

import os

os.environ["MONGO_DB"] = "catalog_test"  # must be set before the app reads it

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    # `with` runs the app's lifespan: connect + create indexes in catalog_test
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def clean_products():
    # Empty the collection before every test (delete_many keeps the indexes; drop would not)
    url = os.getenv("MONGO_URL", "mongodb://localhost:27017")
    with MongoClient(url, serverSelectionTimeoutMS=2000) as sync_client:
        sync_client["catalog_test"]["products"].delete_many({})
    yield
