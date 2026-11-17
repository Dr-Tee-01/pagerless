# 0011 — Load generator: Locust, in-cluster, with a fast-forwarded daily curve

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Pagerless needs constant, believable traffic: to see failures as user impact, to measure SLIs, and to teach later ML detectors what "normal" looks like over a day. We also need a stress mode to find capacity.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| **Locust** | Python (same language as the project); user behaviour as code; load shapes; web UI; CSV stats | Single process tops out at a few thousand rps (plenty here) |
| k6 | Very efficient; great for CI thresholds | JavaScript; a second language for the project |
| `hey` / `wrk` | Trivial to run | Hammer one URL; no user journeys, carts or think time |
| curl loops | Nothing to install | Not realistic; no statistics |

Where to run it:
| Option | Pros | Cons |
|---|---|---|
| From the Mac | Easy to start and stop | Stops when the laptop sleeps; competes with the Mac's CPU |
| **In the cluster** (namespace `loadgen`) | Always on; part of the environment; enters through the gateway Service like a real client | Uses cluster resources (~100 MB) |

## Decision
- Locust, `services/loadgen/locustfile.py`: weighted shopper tasks (browse, search, product page, add, view cart, change quantity, empty cart), each user with their own `X-User-Id`; 409 and 404 count as normal answers, 429 counts as a failure.
- `TrafficShape`: 24-hour curve (night trough, lunch bump, evening peak) compressed into `DAY_SECONDS` (default 600 s), 4 → 40 users; `LOAD_SHAPE=constant` for fixed load; it honours `--run-time`.
- `WAIT_MIN/WAIT_MAX=0` = stress mode.
- One-line summary log every 30 s (sim hour, users, rps, fail %, p50, p95).
- Runs **in the cluster** as `pagerless/loadgen:0.1`, 1 replica, hardened like the apps, web UI via `kubectl port-forward`.

## Consequences
- ✅ Always-on, day-shaped traffic with readable logs; stress tests from the Mac with the same file.
- ✅ First capacity numbers: ~1,100–1,150 rps peak; the gateway's CPU limit is the bottleneck.
- ⚠️ 1 replica only (several would each run the whole curve). Locust's distributed mode would be needed for more load.
- ⚠️ "Checkout" is simulated by emptying the cart until an orders service exists (Phase 5).
