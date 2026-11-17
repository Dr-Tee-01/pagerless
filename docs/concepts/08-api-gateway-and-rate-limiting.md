# 08 — API gateways, rate limiting, and failing well

## In one sentence
An **API gateway** is the single front door to a set of services: it routes each request to the right service, enforces who may do what, limits how fast clients may call (**rate limiting**), and turns downstream failures into clear status codes.

## Analogy: a hotel reception desk
| Gateway | Hotel |
|---|---|
| Gateway | Reception: the only door guests use |
| Routing (`/api/cart` → cart) | "Room service? I'll put you through to the kitchen" |
| Exposing only some routes | Guests can't walk into the staff office (no product deletes) |
| `X-User-Id` → cart id | You can only order to *your own* room |
| **Rate limiting** (429) | "You've rung 100 times this minute, please wait" |
| **502** | "The kitchen isn't answering the phone at all" |
| **504** | "The kitchen picked up, but hasn't said anything for ages" |
| **Request ID** | A ticket number written on every note passed between departments |

## How it works

### Routing as an explicit allow-list
The gateway exposes **only** the routes customers need (`GET /api/products`, `POST /api/cart/items`, …). Anything else (`DELETE /api/products/x`) → **405**: the internal admin operations simply don't exist from the outside. This is safer than a generic "forward everything" proxy.

### Identity: the gateway decides whose cart it is
The client sends `X-User-Id: priya`, and the gateway calls `cart /carts/priya`. The client never names the cart, so it can't reach anyone else's (`X-User-Id: ../carts/tirth` → **400**).
*Real systems* verify identity with a signed token (JWT/OAuth) at the gateway; `X-User-Id` is our stand-in.

### Token-bucket rate limiting
```
 bucket per client: capacity 20 tokens, refill 10 tokens/second
 each request takes 1 token; empty bucket → 429 + Retry-After
 ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓  full: a burst of 20 is fine
 ░░░░░░░░░░░░░░░░░░░░  empty: wait; 10 tokens drip back every second
```
- **Capacity** allows bursts (one page load = many requests). The **refill rate** sets the sustained average.
- **Stored in Redis**, so all gateway copies share one bucket per client. Per-process memory would give each copy its own allowance.
- **Atomic Lua script**, so 100 simultaneous requests allowed **exactly 20**.
- **Redis's clock** (`TIME`) inside the script, so gateway copies with different clocks agree.
- **Response headers:** `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `Retry-After` on 429.

Other algorithms: **fixed window** (simple, but allows 2× bursts at window edges), **sliding window log** (exact, but memory-heavy), **leaky bucket** (smooths output). The token bucket is the common default.

### Fail-open vs fail-closed
If the limiter's Redis is down:
- **Fail-open** (ours): allow requests, log a warning. The shop stays up, briefly without limits.
- **Fail-closed:** reject everything. Safer against abuse, but a Redis blip becomes a full outage.
Choose per feature: rate limiting fails **open**; authentication would fail **closed**. (ADR-0008)
Either way, the limiter must be **fast when broken**: 0.25 s timeouts, 1 retry.

### Status codes when something behind you breaks
| Code | Meaning | Who says it |
|---|---|---|
| **502 Bad Gateway** | Upstream unreachable (connection refused, DNS) | Gateway |
| **503 Service Unavailable** | Service is up but can't do it now (its own dependency is down) | The service itself (cart: "catalog unavailable") |
| **504 Gateway Timeout** | Upstream connected but didn't answer in time | Gateway |
| **429 Too Many Requests** | Rate limit | Gateway |
These codes are **diagnostic signals**: 504 = hung, 502 = down, 503 = "I'm fine, my dependency isn't".

### Timeout layering
Inner calls must time out **before** outer ones: cart → catalog **2 s** < gateway → cart **3 s**. When catalog froze, cart gave up first and returned its precise error ("catalog unavailable"). Reversed, users would see a vague "cart timed out", pointing at the wrong service.

### Readiness of a gateway
The gateway is **always ready** if its process is up: it answers failures itself (502/504) and the limiter fails open. If readiness depended on upstreams, one broken service would pull **every** gateway pod out of the load balancer, a total outage. Dependency health lives on `/status` instead (informational, always 200).

### Request IDs (correlation IDs)
The gateway gives every request an ID (or keeps the caller's), returns it in `X-Request-ID`, sends it to the upstream, and logs it: `rid=8ac1fd83245a4f5d GET /api/cart -> 200 in 1.9 ms`. When a customer reports an error, this ID finds every log line from every service for that one request. This is the seed of distributed tracing (Phase 2).

### Exposure
In containers only the gateway publishes a port (`-p 8006:8000`); catalog and cart are reachable only inside `shop-net`. **Least exposure**: the internal APIs (product writes, any cart id) can't be called from outside.

## How Pagerless uses it
- The gateway sees **every** request: its status codes and latencies become the **SLIs** (error rate, p95 latency) that trigger incidents (Phases 2 and 6).
- **502 vs 504 vs 503** help the agent tell "down" from "hung" from "a dependency is down".
- `/status` is a ready-made agent tool: one call shows which dependency is broken.
- Request IDs let the agent follow one failed request through all services' logs.
- Scenario ideas: rate-limit misconfiguration (everyone gets 429), Redis down (limiter fail-open + carts 503), a hung upstream (504s).

## Common mistakes
- **Open proxy** ("forward /api/* anywhere"): exposes internal admin APIs.
- **Trusting client-supplied resource IDs** (letting the client name the cart).
- **In-memory rate limits with several replicas** (N× the intended limit).
- **Non-atomic limiter logic:** bursts slip through.
- **Outer timeout shorter than inner:** the wrong service gets blamed.
- **Gateway readiness tied to upstreams:** a total outage from one broken service.
- **Slow limiter when Redis is down:** every request pays the timeout. Keep it tiny.

## Interview questions
1. Why put a gateway in front of microservices?
2. Explain the token bucket. Why store it in Redis, and why make it atomic?
3. Fail-open or fail-closed for a rate limiter? For authentication?
4. 502 vs 503 vs 504?
5. How should timeouts be set across a chain of services?
6. Should a gateway's readiness probe check its upstreams?

<details><summary>Answers</summary>

1. One entry point for routing, authentication/authorization, rate limiting, TLS, request IDs, logging and metrics, so each service doesn't reimplement them, and internal APIs aren't exposed.
2. Each client has a bucket of up to N tokens, refilled at R per second; each request spends one, and an empty bucket gives 429. Redis gives one shared bucket across all gateway replicas. Atomic (Lua), because read-refill-spend-write done in separate steps lets concurrent requests overspend.
3. Rate limiter: usually **fail-open**, since availability beats perfect limiting during a Redis blip (add alerting). Authentication: **fail-closed**, because letting unauthenticated users in is worse than an outage.
4. **502**: the gateway couldn't reach the upstream. **503**: a service is reachable but temporarily can't serve (overloaded, or its dependency is down). **504**: the upstream was reached but didn't respond in time.
5. Decreasing inward: each caller's timeout is longer than its callee's (plus retry budget), so the innermost failing component reports first with a precise error, and outer layers don't give up early.
6. Generally **no**. A gateway that can still return clear errors is "ready"; tying readiness to upstreams turns one upstream failure into a full outage. Expose dependency health separately.
</details>
