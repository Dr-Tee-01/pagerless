# 0008 — Gateway: explicit routes, token bucket in Redis, fail-open

**Date:** 2026-11-17 · **Status:** Accepted

## Context
ShopVerse needs one public entry point that routes to catalog and cart, prevents customers from reaching internal operations or other customers' carts, and limits request rates. The limiter sits on every request's path.

## Options considered
**Routing**
| Option | Pros | Cons |
|---|---|---|
| Generic proxy (`/api/{service}/{path}` → anywhere) | Little code | Exposes internal APIs (product writes, any cart id) |
| **Explicit route table** | Only customer operations exist publicly; gateway maps user → cart | One small function per route |
| Off-the-shelf gateway (NGINX, Envoy, Kong) | Production-grade | Hides the concepts we're here to learn; could swap in later |

**Rate limiting**
| Option | Pros | Cons |
|---|---|---|
| In-process counter | Trivial | Each replica has its own counter, giving N× the limit |
| Fixed window in Redis (`INCR` + `EXPIRE`) | Simple | Allows 2× bursts at window edges |
| **Token bucket in Redis via Lua** | Smooth, allows bounded bursts, atomic, shared across replicas | Slightly more code |

**When the limiter's Redis is down**
| Option | Pros | Cons |
|---|---|---|
| **Fail-open** | Shop stays up | No limits during the outage |
| Fail-closed | Never unlimited | A Redis blip becomes a total outage |

## Decision
- Explicit routes; `X-User-Id` header → `/carts/{user}` (stand-in for JWT auth).
- Token bucket per client (`user:<id>`, else `ip:<addr>`), capacity 20, refill 10/s (env-configurable), Lua script using Redis `TIME`, Redis **db 1** (carts use db 0).
- **Fail-open**, with a warning log; limiter timeouts 0.25 s, 1 retry.
- 502 for unreachable, 504 for timeout (3 s); upstream codes pass through.
- `/ready` always 200; dependency health on `/status`.
- `X-Request-ID` generated or propagated, returned, forwarded and logged.

## Consequences
- ✅ 100 simultaneous requests → exactly 20 allowed; other users unaffected.
- ✅ Precise failure signals (502/503/504) for Pagerless to use.
- ⚠️ During a Redis outage there's no rate limiting. Pagerless should alert on the fail-open warning.
- ⚠️ A *hung* (not stopped) Redis would add up to ~0.5 s per request (2 × 0.25 s timeouts).
- ⚠️ `X-User-Id` is trusted blindly; real authentication is out of scope for now.
