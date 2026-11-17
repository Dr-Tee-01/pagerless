"""Connection to MongoDB, and the indexes the products collection needs.

Vocabulary (filing-cabinet analogy):
  database   = the cabinet      ("shop")
  collection = a drawer         ("products")
  document   = one card in it   (one product, stored as BSON, Mongo's binary JSON)
  index      = alphabetical tabs that let Mongo find cards without reading every one
"""

import os

from pymongo import ASCENDING, TEXT, AsyncMongoClient, IndexModel
from pymongo.asynchronous.collection import AsyncCollection

# Indexes, defined once and used by both the app (on startup) and the seed script.
# create_indexes() is safe to run repeatedly: existing indexes are left alone.
PRODUCT_INDEXES = [
    # Filter by category, then sort/filter by price: e.g. "books, cheapest first".
    # Field order matters: equality field (category) first, then range/sort field (price).
    IndexModel([("category", ASCENDING), ("price_cents", ASCENDING)], name="category_price"),
    # Full-text search over name and description. A match in the name counts 3x more.
    IndexModel(
        [("name", TEXT), ("description", TEXT)],
        name="text_search",
        weights={"name": 3, "description": 1},
    ),
]

_client: AsyncMongoClient | None = None


def mongo_settings() -> tuple[str, str]:
    """Where the database is. Read from env vars so the same code works on the Mac,
    in Docker and in Kubernetes, just configured differently."""
    return (
        os.getenv("MONGO_URL", "mongodb://localhost:27017"),
        os.getenv("MONGO_DB", "shop"),
    )


def connect() -> None:
    global _client
    url, _ = mongo_settings()
    # serverSelectionTimeoutMS: if Mongo is down, fail after 2 s instead of the default 30 s,
    # so requests get a quick, clear 503 instead of hanging.
    _client = AsyncMongoClient(url, serverSelectionTimeoutMS=2000)


async def disconnect() -> None:
    if _client is not None:
        await _client.close()


def products() -> AsyncCollection:
    assert _client is not None, "connect() was not called"
    _, db_name = mongo_settings()
    return _client[db_name]["products"]


async def ping() -> bool:
    assert _client is not None
    result = await _client.admin.command("ping")
    return result.get("ok") == 1


async def ensure_indexes() -> None:
    await products().create_indexes(PRODUCT_INDEXES)
