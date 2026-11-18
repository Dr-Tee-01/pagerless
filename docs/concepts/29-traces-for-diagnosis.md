# 29 — Traces for diagnosis: origin vs victims, self time, service graphs

## In one sentence
A trace is the story of **one request** across services; the **deepest failing span** shows where it actually broke (everything above it only reports the failure), the span with the most **self time** shows where the time went, and a **service graph** built from many traces shows which edge (caller → callee) is failing.

## Analogy: a relay race
| Traces | Relay race |
|---|---|
| A trace | One race, all four legs |
| A span | One runner's leg (and the legs they handed off to) |
| Duration | Time from taking the baton to the finish of everything after it |
| Self time | The runner's OWN running, not the time waiting for later legs |
| Deepest failing span | The runner who dropped the baton; the others just report "we lost" |
| Service graph | Which hand-offs between which runners usually go wrong |

## How the agent's tools use it (pagerless/tools/traces.py)
- `get_traces(service, errors_only, minutes, min_duration_ms)`: TraceQL search in Tempo (`{ resource.service.name = "cart" && status = error }`), then for up to 5 traces: the **error path** from the root to the deepest failing span, and the span with the most self time.
- `get_service_graph(minutes)`: from ~30 sampled traces (half of them failing), the edges (gateway → catalog, cart → redis, catalog → mongodb, payment → notifier across Kafka) with calls, errors and latency.
- **Guard rails**: an attribute whitelist (no `db.statement`, no ids); summaries capped; **time-bounded fetches**.

## Lessons
- **An observability query can take the observability stack down.** ~60 unbounded trace-by-id lookups OOMKilled Tempo. Bound each lookup by time (the trace's start ± 1 min), fetch fewer, cap concurrency, set `GOMEMLIMIT`: the same tools then peaked at 268 MiB instead of 881 MiB.
- **Sampling**: keeping every trace at ~30 req/s × 6 services kept Tempo crashing; `parentbased_traceidratio` 0.2 keeps 1 trace in 5 and lets downstream services follow the root's decision, so traces stay whole. Faults affect many requests, so failing traces are still found.
- **A change event isn't always a release**: `kubectl rollout restart` creates a new ReplicaSet with the SAME image. The deploy-history tool now says so (`last_change_kind`); the agent had read a restart as a bad release.

## Common mistakes
- Reading the root span's error as the cause (it's the messenger).
- Using total duration instead of self time to find the slow component.
- Unbounded trace queries against a small Tempo.
- 100 % sampling on a busy system; or head sampling so low that rare errors vanish (tail sampling keeps errors, at more cost).

## Interview questions
1. Why is the deepest failing span a better guess for the origin than the root span?
2. What's the difference between a span's duration and its self time?
3. Why did your trace tool crash Tempo, and how did you fix it?

<details><summary>Answers</summary>

1. Errors propagate up the call chain: the root (the gateway) fails because something it called failed. The deepest failing span has no failing child, so it's where the failure started (or the closest the trace can see).
2. Duration includes the time spent waiting for child spans; self time is duration minus children, i.e. the time spent in that span's own work. The largest self time points at where the time actually went.
3. Each trace-by-id lookup without a time range made Tempo search all its blocks, and dozens in a row exceeded its 1 GiB. Fix: time-bounded lookups (start ± 1 min), fewer traces, fewer concurrent queries, GOMEMLIMIT, and 20 % sampling to reduce what Tempo stores.
</details>
