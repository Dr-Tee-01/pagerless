# 005 — cart service + Redis

**Date:** 2026-11-17 · **Roadmap step:** 1.2 · **Branch:** `step/1.2-cart-redis` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 1: build ShopVerse
   ✅ 1.1 catalog + MongoDB   (products, stored permanently)
   ✅ 1.2 cart + Redis        (shopping carts in fast memory, auto-expiring)   ← this entry
      1.3 gateway · 1.4 run it all together · 1.5 Kubernetes · 1.6 fake shoppers
```

## 🎯 Goal
Build the **cart** service on **Redis** (fast, in-memory, auto-expiring), make it ShopVerse's **first service that calls another service** (catalog), and see how it behaves under concurrency, restarts and outages.

## 🧠 Concepts learned
- **Redis:** data structures (strings, counters, hashes), key naming, TTL and sliding expiry, atomic commands, pipelines/transactions, Lua scripts, AOF persistence, maxmemory + eviction, connection pools → [concepts/07-redis.md](../concepts/07-redis.md)
- **Check-then-act race conditions**, and making multi-step logic atomic
- **Service-to-service calls:** timeouts, a dedicated error (503 "catalog unavailable"), **graceful degradation**
- **Readiness = hard dependencies only:** cart is ready if Redis works, even when catalog is down
- **Retry with exponential backoff** for transient connection errors
- **Dependency injection** (`Depends(get_catalog)`) so tests can swap in a fake catalog

## 🛠 What we built
| File | What it does |
|---|---|
| `scripts/dev-redis.sh` | Starts/stops dev Redis: AOF on, volume `shop-redis-data`, `maxmemory 64mb`, `volatile-lru`, network `shop-net` |
| `services/cart/pyproject.toml`, `uv.lock` | Deps: fastapi, uvicorn, **redis 8.1.0**, httpx2; dev: pytest |
| `services/cart/app/models.py` | `AddItem`, `SetQuantity`, `CartItem`, `Cart` (with totals and `expires_in_seconds`) |
| `services/cart/app/store.py` | Redis access: two hashes per cart, sliding TTL, **`ADD_IF_IN_STOCK` Lua script**, pipelines, **retry/backoff** client |
| `services/cart/app/catalog_client.py` | HTTP client to catalog (2 s timeout); `CatalogUnavailable` on errors, `None` on 404 |
| `services/cart/app/main.py` | `/health`, `/ready` (Redis only), `GET/POST/PUT/DELETE` cart endpoints; 404 unknown product, 409 over stock, 503 for Redis or catalog problems |
| `services/cart/tests/conftest.py`, `test_cart.py` | 15 tests: real Redis (database 15), fake catalog; includes TTL expiry, catalog-down and **concurrency regression** tests |
| `services/cart/Dockerfile`, `.dockerignore` | Same multi-stage, non-root recipe as hello |

## ⌨️ Every command, what it did, what it showed

### Setup
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/1.2-cart-redis` + `lsof` on 6379/8001/8002 | Branch; checked ports | All free |
| 2 | `uv run python -c "import httpx2; …"` | Checked httpx2 has a full HTTP client | `AsyncClient`, `MockTransport`, `HTTPError` present (2.16.2), so used for cart → catalog calls |
| 3 | `docker pull redis:8.0-alpine` | Downloaded Redis | 12 s, **88 MB** (vs 1.27 GB for Mongo) |
| 4 | `uv init --bare --name cart` + `uv add fastapi "uvicorn[standard]" redis httpx2` + `uv add --dev pytest` | Created the project | redis 8.1.0 |
| 5 | `./scripts/dev-redis.sh` | Started Redis | Up; **6 MiB** RAM |
| 6 | `redis-cli INFO server`, `CONFIG GET appendonly / maxmemory / maxmemory-policy` | Checked version and settings | **8.0.6**; `appendonly yes`, `maxmemory 67108864` (64 MB), `volatile-lru` |
| 7 | `SET greeting hello EX 30`, `GET`, `TTL`, `INCR visits` ×3, `HSET cart:demo p1 2 p2 1`, `HGETALL` | A taste of Redis | `OK`, `hello`, `30`, `1 2 3`, `p1 2 p2 1` |
| — | (first attempt used `$R` as a command variable) | | zsh: `command not found: docker exec shop-redis redis-cli`. zsh doesn't word-split variables; used a shell function instead |

### Build and test
| # | Command | What it did | Result |
|---|---|---|---|
| 8 | `uv run pytest -q` | 14 tests (first version) | **14 passed** first time |
| 9 | Ran catalog (`:8001`) + cart (`:8002`) with uvicorn; `POST /carts/tirth/items` ×2 with real product IDs | End to end with the real catalog | 2 × Steel Blender + 1 × Electric Kettle = **932.00**, expires in 86,400 s |
| 10 | `redis-cli --scan --pattern 'cart:tirth:*'`, `HGETALL cart:tirth:qty`, `HGET cart:tirth:products <id>`, `TTL`, `TYPE` | Looked at the cart inside Redis | 2 keys (`…:qty`, `…:products`), both **hash**, TTL 86,400; product snapshot JSON |

### Breaking it
| # | Command | What it did | Result |
|---|---|---|---|
| 11 | `race.py race-a <id> 50` | 💥 50 simultaneous "add 1", plenty of stock | `{201: 50}` → **50** ✅ (HINCRBY is atomic) |
| 12 | `POST /products` (stock 5) on catalog + `race.py race-b <id> 20` | 💥 20 simultaneous "add 1", **stock 5** | `{201: 6, 409: 14}` → **6** ❌ **check-then-act race** |
| 13 | Replaced the Python check + add with the **Lua script** `ADD_IF_IN_STOCK`; `pytest`; restarted cart; `race.py race-b` ×3 | 🔧 Atomic check + add inside Redis | **`{201: 5, 409: 15}` → 5**, three times in a row |
| 14 | Added `test_concurrent_adds_never_exceed_stock`; `pytest` | Regression test for the race | **15 passed** |
| 15 | Restarted cart with `CART_TTL_SECONDS=6`; add at t=0, add at t=4, check at 0/4/8/11 s | 💥 Sliding expiry | t=4: 2 s left → add resets to 6 → t=8: alive (2 s left) → **t=11: gone**, 0 keys left |
| 16 | `docker restart shop-redis` (AOF on) | 💥 Restart with persistence | Cart `tirth` **survived**; TTL kept counting (86,289 → 86,288); log `DB loaded from append only file: 0.002 seconds`; `/data/appendonlydir` holds `.base.rdb`, `.incr.aof`, `.manifest` |
| 17 | `docker run … redis-server --save "" --appendonly no`, `SET`, restart, `GET` | 💥 Restart **without** persistence | Value **gone** |
| 18 | Stopped catalog | 💥 Dependency down | Add → **503 "catalog unavailable"** in 0.03 s (log: `ConnectError: All connection attempts failed`); cart `/ready` still **200** ✅ |
| — | (same moment) `GET /carts/tirth` | Expected 200 | **503 "cart storage unavailable"** ❌ unexpected, while Redis was up |
| 19 | `grep "redis error"` in cart's log | Found the cause | **`Connection closed by server`**: stale pooled connection killed by the restart in #16 |
| 20 | Restart Redis, then `GET /carts/tirth` ×3 | Reproduced on purpose | **503 200 200**: one failure after every restart |
| 21 | Added `retry=Retry(ExponentialBackoff(cap=0.5, base=0.05), retries=3)`, `retry_on_error=[ConnectionError, TimeoutError]`, `health_check_interval=15`; `pytest`; 3× (restart Redis → GET ×3) | 🔧 Retry with backoff | **200 200 200** in all 3 runs; real outage still fails fast: **503 in 0.71 s** |
| 22 | Stopped Redis (catalog also down) | 💥 Hard dependency down | View → 503 "cart storage unavailable"; `/ready` **503**; `/health` **200** ✅ |
| 23 | `./scripts/dev-redis.sh` + restarted catalog | 🔧 Both back | View 200, add 201 |

### Containers
| # | Command | What it did | Result |
|---|---|---|---|
| 24 | `docker build -q -t pagerless/cart:0.1 .` | Built the image | 12 s, **268 MB** |
| 25 | `docker run -d --name catalog --network shop-net -p 8003:8000 -e MONGO_URL=mongodb://shop-mongo:27017 pagerless/catalog:0.1` | catalog as a container | ready |
| 26 | `docker run -d --name cart --network shop-net -p 8004:8000 -e REDIS_URL=redis://shop-redis:6379/0 -e CATALOG_URL=http://catalog:8000 pagerless/cart:0.1` | cart as a container, finding catalog and Redis **by name** | ready; 3 × Self-watering Chair = 615.00; network holds `cart shop-mongo shop-redis catalog` |
| 27 | `docker rm -f catalog cart` + `redis-cli DEL` race/demo carts + `deleteOne` the "Limited Edition Mug" | Cleanup | Redis: only `cart:tirth`; Mongo: back to 5,000 products |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| 50 concurrent increments → exactly 50 | One Redis command is atomic |
| Stock 5 → 6 in the cart under 20 concurrent adds | A **sequence** of commands from the app is not atomic: check-then-act race |
| Lua fix → always exactly 5 | A Lua script runs start to finish inside Redis with nothing in between |
| Timer reset on every change; abandoned cart vanished | Sliding TTL: no cleanup job needed |
| AOF: survived restart; no persistence: wiped | In-memory needs persistence + a volume for data you care about |
| catalog down → add 503, view OK, ready OK | Graceful degradation, and readiness depends only on hard dependencies |
| One 503 after each Redis restart, though Redis was healthy | **Stale connection pool**. The fix is retries. A realistic failure Pagerless must learn: "dependency recovered, app still erroring" |
| MongoDB (step 1.1) didn't have this problem | PyMongo retries reads by default (`retryReads=true`); redis-py needed it configured |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `command not found: docker exec shop-redis redis-cli` | zsh doesn't split `$R` into words | Use a function: `R(){ docker exec shop-redis redis-cli "$@"; }` |
| Cart held 6 of a product with stock 5 | Check-then-act race (read in Python, then increment) | Atomic Lua script `ADD_IF_IN_STOCK` + regression test |
| `GET /carts/…` → 503 once after every Redis restart (`Connection closed by server`) | Pooled connections killed by the restart; no retry configured | `Retry(ExponentialBackoff(...), retries=3)` on `ConnectionError`/`TimeoutError` + `health_check_interval=15` |

## 🤔 Decisions made
- Carts in Redis: two hashes, sliding TTL, AOF, `volatile-lru`, atomic Lua add, retry/backoff → [ADR-0007](../decisions/0007-carts-in-redis.md)
- cart → catalog over HTTP with a 2 s timeout; **readiness ignores catalog**
- `cart_id` restricted to `[A-Za-z0-9_-]{1,64}` (the gateway will map users to cart IDs in step 1.3)
- Prices in the cart are **snapshots** at add time
- Local ports: catalog 8001, cart 8002 (uvicorn); catalog 8003, cart 8004 (containers)

## ✅ Check your understanding
1. 50 simultaneous adds gave exactly 50, but 20 simultaneous adds with stock 5 gave 6. Why the difference?
2. Why does `/ready` stay green when catalog is down, but go red when Redis is down?
3. After the AOF restart, the cart's TTL was still about 86,288 s rather than reset to 86,400. Why?
4. Redis was healthy, yet the cart returned a 503 once after Redis restarted. What happened?

<details><summary>Answers</summary>

1. Each `HINCRBY` is a single atomic command, so increments never collide. The stock check was a *separate* step done in Python before the increment, so two requests could both read "4", both pass the check, and both increment → 6. The Lua script makes check + increment a single atomic unit.
2. Readiness answers "can I do my job?". Without Redis, cart can't do anything. Without catalog, cart can still show and edit carts; only adding new products fails. Marking cart unready would pull it out of the Service and make *everything* fail, which is worse.
3. Redis stores the **absolute expiry time** with the key, and AOF replays it, so the countdown continues across restarts.
4. The client reuses a **pool** of open connections. The restart killed them, and the next request used a dead one (`Connection closed by server`). With retry + backoff, the client reconnects and retries transparently.
</details>

## 💼 Interview talking points
- "I load-tested my cart with 20 concurrent adds against a stock of 5 and found a check-then-act race (6 items in the cart). I fixed it with an atomic Redis Lua script and added a concurrency regression test."
- "My cart degrades gracefully: if catalog is down, users can still view and edit carts; only adding new products fails, with a clear 503. Readiness depends only on Redis."
- "I found that every Redis restart caused exactly one failed request, because pooled connections went stale. I fixed it with exponential-backoff retries on connection errors, then verified 0 errors across 3 restarts while real outages still fail in under a second."
- "Carts use sliding TTLs, so abandoned carts clean themselves up without a cron job, and AOF persistence means a Redis restart doesn't empty everyone's cart."

## ❓ Open questions / revisit later
- Stock isn't reserved: two different carts can each hold all 5. Real reservation belongs to checkout/orders (Phase 5).
- Cart prices are snapshots; checkout should re-price.
- Still open: OrbStack memory, licensing; MongoDB auth (step 1.5).

## ⏭ Next step
**1.3 gateway:** one front door for ShopVerse. It routes `/catalog/...` and `/cart/...` to the right service and adds **rate limiting** in Redis (token bucket).
