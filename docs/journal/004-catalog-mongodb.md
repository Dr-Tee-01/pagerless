# 004 — catalog service + MongoDB

**Date:** 2026-11-17 · **Roadmap step:** 1.1 · **Branch:** `step/1.1-catalog-mongodb` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phase 0: tools, Docker, Kubernetes
👉 Phase 1: build ShopVerse, the shop app we'll break later
     ✅ 1.1 catalog + MongoDB   ← this entry
        1.2 cart + Redis · 1.3 gateway · 1.4 run it all together · 1.5 Kubernetes · 1.6 fake shoppers
```

## 🎯 Goal
Build the first real ShopVerse service, a **product catalog** that **remembers** data in **MongoDB**. Learn documents, collections, indexes and `explain()`, and see how the service behaves when its database disappears.

## 🧠 Concepts learned
- **MongoDB:** documents/BSON, collections, ObjectId, queries, aggregation pipelines, indexes (compound + text), the ESR rule, `explain()`, volumes, container networking → [concepts/06-mongodb.md](../concepts/06-mongodb.md)
- **Liveness vs readiness for a service with a dependency:** `/health` ignores the DB, `/ready` checks it
- **Fail fast:** a 2 s DB timeout turns an outage into a quick, clear 503
- **Money as integers** (`price_cents`), never floats
- **Container-to-container networking:** `localhost` inside a container is the container itself; use a Docker network and names

## 🛠 What we built
| File | What it does |
|---|---|
| `services/catalog/pyproject.toml`, `uv.lock` | Deps: fastapi, uvicorn, **pymongo 4.20**; dev: pytest, httpx2 |
| `services/catalog/app/models.py` | Pydantic shapes: `ProductIn` (create), `ProductUpdate` (all optional), `Product` (+ `id`). Rejects bad input with 422 |
| `services/catalog/app/db.py` | Async Mongo client from env vars (`MONGO_URL`, `MONGO_DB`), 2 s timeout, index definitions (`category_price`, `text_search`) |
| `services/catalog/app/main.py` | `/health`, `/ready`, CRUD on `/products`, filters (category, price range), text search `q=`, pagination, `/categories` aggregation; DB errors → 503 |
| `services/catalog/app/seed.py` | Inserts N deterministic fake products in 8 categories and creates indexes |
| `services/catalog/tests/conftest.py`, `test_products.py` | 11 integration tests against the real Mongo, in a separate `catalog_test` database |
| `services/catalog/Dockerfile`, `.dockerignore` | Same multi-stage, non-root recipe as hello |
| `scripts/dev-mongo.sh` | Starts/stops the dev MongoDB (volume, network, memory cap); safe to run repeatedly |

## ⌨️ Every command, what it did, what it showed

### Database
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/1.1-catalog-mongodb` | Branch for this step | |
| 2 | `lsof -nP -iTCP:27017 -sTCP:LISTEN` | Checked MongoDB's standard port is free | free |
| 3 | `docker pull mongo:8.0` | Downloaded MongoDB | 48 s, **1.27 GB** |
| 4 | `docker run -d --name shop-mongo -p 27017:27017 -v shop-mongo-data:/data/db --memory 768m mongo:8.0 --wiredTigerCacheSizeGB 0.25` | Started MongoDB with a **volume** for data and capped memory | Running |
| 5 | `docker exec shop-mongo mongosh --eval 'db.runCommand({ping:1})'` (+ `db.version()`, `listDatabases`) | Checked it answers | `{"ok":1}`, **8.0.38**, only system DBs (admin, config, local), **99 MiB** RAM |

### The service
| # | Command | What it did | Result |
|---|---|---|---|
| 6 | `uv init --bare --name catalog` + `uv add fastapi "uvicorn[standard]" pymongo` + `uv add --dev pytest httpx2` | Created the project and its dependencies | pymongo 4.20.0, fastapi 0.163.1, pydantic 2.14.3 |
| 7 | `uv run python -m app.seed --count 5000` | Dropped `shop.products`, inserted 5,000 fake products, created indexes | **1.5 s**; indexes `_id_`, `category_price`, `text_search`; data 1,013 KB, indexes 356 KB |
| 8 | `mongosh shop --eval 'printjson(db.products.findOne())'` | Looked at one stored document | ObjectId `_id`, `tags` list stored inside the document |
| 9 | `uv run uvicorn app.main:app --port 8001` + `curl` each endpoint | Tried the API by hand | `/ready` ok; books cheapest first; search "headphones" → **133**; `/categories` counts + average prices; POST → PATCH (stock 10 → 7) → DELETE 204 → GET 404; negative price → **422** |
| 10 | `uv run pytest -q` | 11 integration tests against the real Mongo (`catalog_test` DB) | **11 passed in 0.13 s** |

### Proving the indexes (`explain("executionStats")`)
| Query | Plan | Docs read | Returned |
|---|---|---|---|
| books ≤ 300.00, cheapest first | `FETCH ← IXSCAN` (category_price) | **51** | 51 |
| same, index forbidden (`hint({$natural:1})`) | `SORT ← COLLSCAN` | **5,000** | 51 |
| text search "headphones" | `TEXT_MATCH ← FETCH ← IXSCAN` | 133 | 133 |
| stock < 5 (no index on stock) | `COLLSCAN` | 5,000 | 48 |

All took ~0 ms at 5,000 documents; the docs-read count is what grows with data size.

### Breaking it
| # | Command | What it did | Result |
|---|---|---|---|
| 11 | `docker stop shop-mongo` (catalog left running) | 💥 Database disappears | `/health` **200** in 0.002 s · `/ready` **503** in 2.4 s · `/products` **503 "database unavailable"** in 2.5 s · log: `Connect call failed ('127.0.0.1', 27017)` |
| 12 | `docker start shop-mongo` | 🔧 Database back | catalog **recovered by itself** (no restart): `/ready` 200, `/products` 200 |
| 13 | `docker rm -f shop-mongo` | 💥 Deleted the database **container** entirely | 0 containers; volume `shop-mongo-data` still exists |
| 14 | Same `docker run … -v shop-mongo-data:/data/db …` as #4 | 🔧 Brand-new container on the old volume | **5,000 products and all 3 indexes still there** ✅ (took >2 min; see open questions) |
| 15 | `docker build -q -t pagerless/catalog:0.1 .` | Built the image | 11 s, **272 MB** |
| 16 | `docker run -d --name catalog-test -p 8003:8000 pagerless/catalog:0.1` | 💥 Ran catalog in a container with the default `MONGO_URL=localhost:27017` | `/health` ok, `/ready` **"database unreachable"**: inside a container, localhost is the container itself |
| 17 | `docker network create shop-net` + `docker network connect shop-net shop-mongo` | 🔧 One network for both containers | |
| 18 | `docker run -d --name catalog --network shop-net -p 8003:8000 -e MONGO_URL=mongodb://shop-mongo:27017 pagerless/catalog:0.1` | Ran catalog on the network, addressing Mongo **by name** | `/ready` ok; 587 toys; `shop-mongo` resolves to `192.168.117.2` inside catalog |
| 19 | `docker rm -f catalog` | Cleanup (Mongo left running) | |
| 20 | `./scripts/dev-mongo.sh` + `uv run pytest -q` | Tested the helper script | "shop-mongo is up…"; 11 passed |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| Pydantic returned 422 for a negative price before our code ran | Validation at the edge; Mongo itself would have accepted anything |
| Index: 51 docs read; no index: 5,000 | Indexes turn "read everything" into "jump to the answer"; this gap grows with data |
| No-index plan had an extra in-memory `SORT` | A good compound index also delivers results **in order** |
| DB down → `/health` 200, `/ready` 503, requests 503 in ~2 s | Correct design: Kubernetes won't restart pods for a DB problem, will stop routing traffic, and clients get a fast clear error |
| catalog reconnected automatically | The driver retries; no restart needed |
| Data survived deleting the container | Volumes separate data from the container's lifetime |
| `localhost` failed inside a container; the container name worked on a network | Each container has its own network namespace; names come from Docker's DNS |
| Mongo logs: `Connection not authenticating` | No password yet: OK on a laptop only |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `ModuleNotFoundError: No module named 'tomllib'` | My check line used macOS's Python 3.9 (`python3`), which lacks `tomllib` | Not a project problem; use `uv run python` for anything project-related |
| catalog container: `/ready` → database unreachable | `localhost:27017` inside the container points at the container itself | Docker network `shop-net` + `MONGO_URL=mongodb://shop-mongo:27017` |
| Recreating the Mongo container took >2 min (normally seconds) | **Unconfirmed.** The container showed "Up 19 minutes" when checked, which suggests the Mac paused (sleep/idle) mid-command | Result was correct; watch for it again |

## 🤔 Decisions made
- **PyMongo async client** (Motor is deprecated) → [ADR-0006](../decisions/0006-pymongo-async-driver.md)
- **Prices as integer cents/paise** (`price_cents`)
- **`/health` = liveness (no DB check), `/ready` = readiness (pings DB)** for every service with a dependency
- **2 s `serverSelectionTimeoutMS`**: fail fast with a 503
- **Integration tests use the real Mongo** in a separate `catalog_test` database (not a fake)
- Dev Mongo: **volume + `shop-net` network + memory cap**, started via `scripts/dev-mongo.sh`
- Port **8003** for running catalog in Docker by hand (8080 is orderbook's)

## ✅ Check your understanding
1. Why did the indexed query read 51 documents but the forced scan read 5,000?
2. When Mongo was stopped, why is it *good* that `/health` still said OK?
3. Why did the catalog container fail with `localhost:27017` when the same code worked on the Mac?
4. What made the data survive deleting the Mongo container?

<details><summary>Answers</summary>

1. The `category_price` index is sorted by category then price, so Mongo jumped straight to the "books" section and walked only the prices ≤ 300.00 (exactly 51). Without it, Mongo had to check every product, then sort the matches in memory.
2. `/health` is the **liveness** probe. If it failed, Kubernetes would restart catalog, which can't fix a database outage and would just cause restart loops. `/ready` (readiness) failing is the right signal: "don't send me traffic for now".
3. Every container has its own network namespace. Inside the catalog container, `localhost` is the catalog container itself, which has no Mongo. On a shared Docker network, the name `shop-mongo` resolves to Mongo's address.
4. The **volume** `shop-mongo-data`, mounted at `/data/db`. Mongo writes its files there, outside the container's own writable layer, so a new container mounting the same volume sees the same data.
</details>

## 💼 Interview talking points
- "I verified index usage with `explain()`: the compound index (equality field first, then sort/range) cut documents examined from 5,000 to 51 and removed an in-memory sort."
- "My services separate liveness from readiness: liveness never checks dependencies, readiness does, so a database outage stops traffic instead of causing a restart storm."
- "I set a 2-second server-selection timeout, so database outages surface as fast 503s instead of 30-second hangs that pile up requests."
- "Integration tests run against a real MongoDB in an isolated database, not a mock, so index and query behaviour are actually tested."

## ❓ Open questions / revisit later
- Why the container recreate (#14) took >2 minutes.
- MongoDB has **no authentication**: add a user and password via a Kubernetes Secret in step 1.5.
- `stock < 5` does a full scan. If "low stock" becomes a real query, it needs an index, which is a good "missing index" failure scenario for Phase 3/9.
- Text search uses Mongo's classic `$text` index; vector search comes later for Pagerless's RAG (Phase 7).

## ⏭ Next step
**1.2 cart + Redis:** a shopping-cart service storing carts in Redis (in-memory, with auto-expiry).
