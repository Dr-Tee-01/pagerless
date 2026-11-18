# 0029 — Trace tools for the agent, 20 % sampling, a Tempo that queries can't knock over

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 7.1: give the agent traces so it can separate the cause from downstream symptoms. Tempo (1 Gi) had been OOMKilled 15 times in the hours since step 5.2 increased trace volume, and once more when the first version of the tools fetched ~60 traces in a row.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Tools | **`get_traces` (TraceQL search + per-trace error path, deepest failing span, most self time) and `get_service_graph` (edges from ~30 sampled traces)** | Raw trace JSON; Tempo's metrics-generator service graph | Summaries keep tokens low; the metrics generator isn't enabled (more memory) |
| Leak review | **Whitelisted span attributes; shop services only** | All attributes | `db.statement` holds queries and ids; nothing chaos-related reaches Tempo |
| Sampling | **`parentbased_traceidratio`, 0.2, in shop-config** (env vars; no code change) | 100 %; tail sampling in a collector | Laptop memory; tail sampling needs a collector with buffering |
| Tempo protection | **Time-bounded trace fetches (start ± 1 min), fewer traces, `querier.max_concurrent_queries: 2`, `search.concurrent_jobs: 50`, `GOMEMLIMIT=850MiB`** | More memory | Peak during the tools 881 → 268 MiB without more RAM |
| Prompt | **One general rule**: when several services look broken, use traces; the deepest failing span / the worst edge points at the origin | Scenario hints | No overfitting (journal 019); one change at a time |
| Deploy history | **`last_change_kind`: NEW IMAGE vs SAME IMAGE (restart / config change)** | Leave it to the model | A restart looked like a release to the agent: a tool fact, not a hint |

## Decision
As above.

## Consequences
- ✅ The agent localised a latency fault to catalog (not the gateway or cart that also looked slow) using traces.
- ⚠️ 1 trace in 5: individual failing requests may have no trace; incidents have many.
- ⚠️ The prompt changed (new hash): the 4.4 accuracy number doesn't carry over; re-evaluate before comparing.
