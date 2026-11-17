# 0007 — Store carts in Redis (AOF + TTL + atomic Lua), validate with catalog

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Carts change constantly, must be fast, and are temporary: abandoned carts should disappear on their own. Adding an item requires knowing the product exists, its price, and its stock, which catalog owns.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| Carts in MongoDB | Already running; durable | Slower for high-churn writes; expiry needs TTL indexes; doesn't teach Redis |
| **Carts in Redis hashes with TTL** | Very fast; built-in expiry; atomic increments; matches real e-commerce | In-memory, so needs persistence (AOF) and a memory policy |
| Carts only in the browser | No server state | Lost across devices; no server-side validation |

Stock check, if done in Python first and then the increment: **raced** (20 concurrent adds, stock 5 → 6). Alternatives: WATCH/MULTI with retries, or a **Lua script**.

## Decision
- Two hashes per cart (`cart:<id>:qty`, `cart:<id>:products`), **sliding TTL** (`CART_TTL_SECONDS`, default 1 day).
- **AOF persistence** on a volume; `maxmemory 64mb` with `volatile-lru`.
- **Atomic add via a Lua script** (`ADD_IF_IN_STOCK`): check + increment + snapshot + TTL in one step.
- cart **calls catalog** over HTTP (2 s timeout) to validate products and snapshot name and price. If catalog is down: adding → 503, viewing still works (graceful degradation). Readiness depends on **Redis only**.
- redis-py client with **retry + exponential backoff** on connection errors, so a Redis restart doesn't surface as errors.

## Consequences
- ✅ Fast, self-cleaning carts; correct under concurrency (regression test included).
- ✅ The cart → catalog dependency gives Pagerless a realistic "the error is in cart, the cause is in catalog" scenario.
- ⚠️ Prices are snapshots from add time. A price change in catalog doesn't update existing carts (normal for carts; checkout would re-price).
- ⚠️ The stock check is per cart, not a reservation. Two different carts can each hold all 5. Real stock reservation belongs to checkout/orders (Phase 5).
