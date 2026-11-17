# 0006 — Talk to MongoDB with PyMongo's async client

**Date:** 2026-11-17 · **Status:** Accepted

## Context
The catalog service is built on FastAPI, which is **async**: one process handles many requests at once by switching between them while each waits on I/O, such as a database. The MongoDB driver should be async too, otherwise every DB call blocks all the other requests.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| **PyMongo `AsyncMongoClient`** (pymongo ≥ 4.13; we have 4.20) | Official driver, native asyncio, maintained by MongoDB | Newer API; fewer old tutorials |
| Motor | Was the standard async driver for years | **Deprecated** by MongoDB in favour of PyMongo's async API |
| Sync PyMongo in an async app | Simplest | Blocks the event loop, so throughput collapses under load |
| An ODM (Beanie, etc.) | Models + queries in one | Extra abstraction hides what Mongo is doing, which is bad for learning and for diagnosing slow queries |

## Decision
PyMongo's `AsyncMongoClient`, with **Pydantic** models for validation (`app/models.py`) and plain PyMongo queries (`app/db.py`, `app/main.py`).

## Consequences
- ✅ Raw queries stay visible, so `explain()` maps one-to-one to the code.
- ✅ The tests use the **sync** `MongoClient` for setup (emptying the collection), showing both APIs.
- ⚠️ In the async API some calls return a cursor **after an `await`** (`await collection.aggregate(...)`, `await collection.list_indexes()`), while `find()` returns a cursor directly and `.to_list()` is awaited. Easy to mix up.
- Settings come from env vars (`MONGO_URL`, `MONGO_DB`) so the same image works on the Mac, in Docker and in Kubernetes.
