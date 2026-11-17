# 006 — gateway: the front door, with rate limiting

**Date:** 2026-11-17 · **Roadmap step:** 1.3 · **Branch:** `step/1.3-gateway` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 1: build ShopVerse
   ✅ 1.1 catalog + MongoDB
   ✅ 1.2 cart + Redis
   ✅ 1.3 gateway: one front door + rate limiting   ← this entry
      1.4 run it all together · 1.5 Kubernetes · 1.6 fake shoppers
```

## 🎯 Goal
One public entry point for ShopVerse that **routes** requests, **restricts** what customers can do (read products, only *their own* cart), **rate-limits** each client, gives every request an **ID**, and turns failures behind it into **precise status codes**.

## 🧠 Concepts learned
- **API gateway:** explicit routes, identity → resource mapping, least exposure → [concepts/08-api-gateway-and-rate-limiting.md](../concepts/08-api-gateway-and-rate-limiting.md)
- **Token-bucket rate limiting** in Redis with an atomic Lua script; 429 + `Retry-After`
- **Fail-open vs fail-closed**
- **502 vs 503 vs 504** as diagnostic signals
- **Timeout layering:** inner timeouts shorter than outer ones
- **Gateway readiness** shouldn't depend on upstreams
- **Request (correlation) IDs**

## 🛠 What we built
| File | What it does |
|---|---|
| `services/gateway/app/upstreams.py` | httpx2 clients for catalog and cart (3 s timeout); `UpstreamUnreachable` (→ 502) and `UpstreamTimeout` (→ 504); pluggable transport for tests |
| `services/gateway/app/ratelimit.py` | `TOKEN_BUCKET` Lua script (Redis `TIME`), `RateLimiter.check()` → `Decision`; **fail-open**; 0.25 s timeouts, 1 retry; Redis db 1 |
| `services/gateway/app/main.py` | 8 public `/api` routes; `X-User-Id` → own cart; rate-limit dependency; request-ID + access-log middleware; `/health`, `/ready`, `/status` |
| `services/gateway/tests/conftest.py`, `test_gateway.py` | 15 tests: fake upstreams via `MockTransport` (incl. connect errors and timeouts), real Redis db 14 for limiting |
| `services/gateway/Dockerfile`, `.dockerignore` | Same recipe as the other services |

## ⌨️ Every command, what it did, what it showed

### Setup
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/1.3-gateway` | Branch | |
| 2 | `lsof -nP -iTCP:8000 -sTCP:LISTEN` | Checked the planned port | **IN USE** |
| 3 | `ps -o command= -p <pid>` | What's using it? | `Python -m modlab.server` (macOS system Python 3.9): **another project of yours**, not touched. Gateway uses **8005** (local) / **8006** (container) |
| 4 | `uv run python -c "import httpx2 …"` | Checked httpx2's API | `TimeoutException`, `ConnectError`, `MockTransport(handler)` present |
| 5 | `uv init --bare --name gateway` + `uv add fastapi "uvicorn[standard]" redis httpx2` + `uv add --dev pytest` | Created the project | |
| 6 | `uv run pytest -q` | 15 tests | **15 passed in 0.28 s** (first run) |

### Full chain
| # | Command | What it did | Result |
|---|---|---|---|
| 7 | Started catalog `:8001`, cart `:8002`, gateway `:8005` (uvicorn) | Ran everything locally | `/status`: catalog ready, cart ready, Redis ok |
| 8 | `GET /api/products?q=yoga` → `POST /api/cart/items` (2×) → `GET /api/cart` with `X-User-Id: priya` | Shopped through the front door | Kids' Yoga Mat; cart `priya`: 2 items, 19,654.00; headers `x-ratelimit-limit: 20`, `x-ratelimit-remaining: 18`, `x-request-id: 8ac1fd83245a4f5d` |
| 9 | `DELETE /api/products/<id>`, `GET /api/cart` (no user), `GET /api/cart` with `X-User-Id: ../carts/tirth` | What customers can't do | **405**, **401**, **400** |
| 10 | `grep rid= gateway.log` | Access log | `rid=8ac1fd83245a4f5d GET /api/cart -> 200 in 1.9 ms` etc. |

### Breaking it
| # | Command | What it did | Result |
|---|---|---|---|
| 11 | `flood.py flooder 40 sequential` | 💥 40 rapid requests from one user (capacity 20, refill 10/s) | `{200: 21, 429: 19}` in 0.15 s; first 429 at #22; `Retry-After: 1s` |
| 12 | `flood.py shopper 3 sequential` (right after) | Another user meanwhile | `{200: 3}`: separate buckets |
| 13 | wait 2 s, `flood.py flooder 5` | Refill | `{200: 5}` |
| 14 | `flood.py burst 100 concurrent` | 💥 100 at the same instant | **`{200: 20, 429: 80}`**: atomic bucket |
| — | First attempt at #15 | | zsh: `no matches found: localhost:8005/api/products?limit=1` (unquoted `?` is a filename pattern). Script exited **with catalog still frozen**; unfroze it with `kill -CONT` and reran with quoted URLs |
| 15 | `kill -STOP <catalog pid>` | 💥 catalog **frozen**: alive, never answers | browse **504 "catalog timed out" in 3.0 s**; add-to-cart **503 "catalog unavailable" in 2.0 s** (from cart, its 2 s timeout fires first); view cart **200** |
| 16 | `kill -CONT`, then `kill <catalog pid>` | 💥 catalog **stopped** | browse **502 "catalog unreachable"** in 0.009 s; add **503** (cart); view **200**; gateway `/ready` **200**; `/status`: `"catalog":"catalog unreachable: ConnectError"` |
| 17 | Restarted catalog; `docker stop shop-redis` | 💥 Redis down (limiter + carts) | browse **200** in 0.006 s, no rate-limit header (**fail-open**; log `rate limiter unavailable, allowing request (fail-open)`); view cart **503** in 1.4 s; `/status` shows cart not ready + Redis unreachable |
| 18 | `./scripts/dev-redis.sh` | 🔧 Redis back | browse 200 (remaining 19), cart 200 |

### Containers
| # | Command | What it did | Result |
|---|---|---|---|
| 19 | `docker build -q -t pagerless/gateway:0.1 .` | Built the image | 10 s, **268 MB** |
| 20 | `docker run` catalog + cart (no `-p`!) + gateway `-p 8006:8000` on `shop-net` | All three as containers; only the gateway published | `/status` all ready; add 201; cart `docker-demo` 1 item |
| 21 | `curl localhost:8003/health` | Is catalog reachable from the Mac? | **000 (no)**: internal only |
| 22 | `docker rm -f catalog cart gateway` | Cleanup | |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| The gateway, not the client, picked the cart id | Customers can't reach other carts, by design |
| 21 of 40 allowed in a 0.15 s burst; exactly 20 of 100 concurrent | Capacity = burst size; the refill adds ~1.5 tokens per 0.15 s; the Lua script makes it atomic |
| Frozen catalog → 504 after 3 s; stopped catalog → 502 instantly | The code tells you **how** an upstream is broken |
| Add-to-cart gave cart's own **503** at 2.0 s, before the gateway's 3 s | **Timeout layering** works: the innermost failing component reports precisely |
| Gateway `/ready` stayed 200 through every outage | One broken upstream doesn't take the front door down |
| Redis down → browsing unaffected, carts 503 | Fail-open limiter; carts genuinely need Redis |
| Only the gateway's port is published | Least exposure |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| Port 8000 in use | `modlab.server` (another project) | Gateway on 8005 / 8006 |
| zsh: `no matches found: …?limit=1` | zsh treats an unquoted `?` as a glob | Quote URLs: `curl 'localhost:8005/api/products?limit=1'` |
| Script exited with catalog left frozen | `set -e`-like exit on the zsh error, before `kill -CONT` ran | Unfroze manually (`kill -CONT <pid>`); in future, put the unfreeze in a `trap` |

## 🤔 Decisions made
- Explicit routes, token bucket in Redis db 1, fail-open, 502/504 mapping, `/status` → [ADR-0008](../decisions/0008-gateway-rate-limiting.md)
- Rate limit **20 burst / 10 per second** per user (or per IP), configurable via env
- Timeouts: cart → catalog **2 s** < gateway → upstream **3 s**
- Ports: gateway **8005** local, **8006** container (8000 = modlab, 8080 = orderbook)

## ✅ Check your understanding
1. Why does the gateway, not the customer, decide the cart id?
2. 100 requests arrived at the same instant and exactly 20 got through. What makes that exact?
3. During the catalog freeze, why did "add to cart" return cart's 503 after 2 s instead of the gateway's 504 after 3 s, and why is that good?
4. Why does the gateway stay "ready" when catalog is down?

<details><summary>Answers</summary>

1. If the client named the cart, anyone could read or modify anyone else's by changing the id. The gateway maps the caller's identity (`X-User-Id`, later a verified token) to their cart, so the only cart reachable is their own.
2. The read-refill-spend-save logic runs as one **atomic Lua script** inside Redis. Concurrent requests are processed one after another, so the 21st finds the bucket empty.
3. Cart's call to catalog times out at **2 s**, before the gateway's 3 s timeout on cart. So cart answers first with a precise "catalog unavailable". If the gateway timed out first, the user would see "cart timed out", blaming the wrong service.
4. It can still do its job: answer quickly, with a clear 502/504 for the broken parts while the rest of the shop works. If readiness depended on catalog, Kubernetes would remove every gateway pod and the **whole** shop would go down.
</details>

## 💼 Interview talking points
- "My gateway is an explicit allow-list: customers can read products and manage only their own cart; internal writes return 405 from outside, and only the gateway's port is published."
- "I rate-limit with a Redis token bucket implemented as an atomic Lua script using Redis's clock, so it's exact across replicas: 100 concurrent requests, exactly 20 admitted."
- "The limiter fails open with 250 ms timeouts: a Redis outage removes limits briefly but never takes the shop down."
- "I froze an upstream with SIGSTOP to verify behaviour: a hung service gives 504 after 3 s, a dead one 502 instantly, and because cart's inner timeout (2 s) is shorter than the gateway's (3 s), the error names the real culprit."

## ❓ Open questions / revisit later
- **No real authentication:** `X-User-Id` is trusted. Add JWT verification at the gateway later (fail-**closed**).
- A **hung** Redis (vs stopped) would add up to ~0.5 s per request through the limiter. Test it with `docker pause shop-redis` in Phase 3.
- Services don't log the forwarded `X-Request-ID` yet. Structured logging with request IDs in every service comes in Phase 2.
- The fail-open warning should become an alert (Phase 6).

## ⏭ Next step
**1.4 Docker Compose:** run the whole shop (MongoDB, Redis, catalog, cart, gateway) with **one command**, replacing the scripts and the long `docker run` lines.
