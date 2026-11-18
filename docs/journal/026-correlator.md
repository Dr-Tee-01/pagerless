# 026 — The correlator: 91 alerts become 1 incident, "suspect: redis"

**Date:** 2026-11-18 · **Roadmap step:** 6.4 · **Branch:** `step/6.4-correlator` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phase 6: ML detection → 🎯 M4 reached
   ✅ 6.1 baselines · ✅ 6.2 Isolation Forest · ✅ 6.3 log patterns
   ✅ 6.4 correlator: alerts → incidents with ranked suspects   ← this entry
Phase 7: smarter agent (next)
```
**Analogy:** an emergency dispatcher. Ten calls about smoke on one street in five minutes are one fire; the question is which building is burning, and the street map (who shares a wall with whom) answers it.

## 🎯 Goal
Group anomalies into incidents. Done when: 50 alerts → 1 incident with ranked suspects.

## 🧠 Concepts learned
- **Alert grouping, Redis sorted sets as a sliding window, dependency graphs, victims vs causes, incident grading** → [concepts/28-correlation.md](../concepts/28-correlation.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `pagerless/src/pagerless/correlator/topology.py` | `DEPENDS_ON` graph, `dependencies()`, `depth()`, components and their owners |
| `correlator/alerts.py` | One `Alert` shape; converters from the baseline, the forest and log findings; mentions ("…redis…") |
| `correlator/correlate.py` | `Correlator` (Redis: incident = sorted set, 5 min quiet closes it, pipelined updates, 24 h TTL), `rank()` (distinct evidence, mentions ×2, victim ×0.3, depth bonus) |
| `correlator/__main__.py` | `run --from --to [--out]`: all three detectors over a range → correlator → incidents |
| `chaos/runner/runner/detect_eval.py` + `runner incident-eval` | Grader: faults detected, split, false incidents, top suspect = root-cause service |
| `detectors/logpatterns.py`, `loki.py` | Ids masked inside messages before Loki groups them; `level` selected as a label; only `msg` + `error` returned per line; queries sliced (30 min counts, 10 min / 1,000-line pages) with one retry |
| Tests | 5 correlator tests (local Redis db 13) + 1 grading test |
| ADR-0028, concept 28 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/6.4-correlator`; `docker compose up -d redis`; Loki retention | | Redis healthy; Loki keeps 48 h |
| 2 | `uv add "redis>=8.1.0"`; write `topology.py`, `alerts.py`, `correlate.py`; `tests/test_correlator.py` | | 5 passed (Redis outage → redis ranked first; slow catalog outranks gateway; a 700 s gap opens a new incident; sliding window) |
| 3 | `python -m pagerless.correlator run --from 16:00 --to 16:45` | **The done-when test** | **121 alerts → 2 incidents**: 16:08-16:12 (30 alerts, suspects catalog 1.2, gateway 0.6, cart 0.4) = the latency fault; **16:35-16:40: 91 alerts → 1 incident, suspects redis 82.5, gateway 4.5, cart 2.6** = Redis down + process kill |
| 4 | `runner incident-eval` + test | Grader | 28 passed |
| 5 | Correlate 08:30-12:30 (this morning's eval) | Measure on 9 graded faults | ❌ Loki `400`: "maximum number of series (500) reached" |
| 6 | Mask ids in `msg` (`label_format` + `regexReplaceAll`) | Before the logging fix, access messages held real ids | 40 series for 08:00-08:30 |
| 7 | Retry | | ❌ `502` from Grafana's proxy ("timeout awaiting response headers") |
| 8 | Select `level` as a stream label; slice raw lines (10 min) and counts (30 min); retry once on 502/504 | | ❌ still `502` on 10:50-11:00 raw lines |
| 9 | Grafana and Loki logs | Real cause | Loki: `ResourceExhausted … grpc: received message larger than max`: error lines with full tracebacks (before the logging fix) |
| 10 | `| json msg, error | line_format "{{.msg}}\t{{.error}}" | keep app, level` | Return only what Drain needs | 10:50-11:00: 160 small lines |
| 11 | Correlate 08:30-12:30 → `runner incident-eval` | **The measurement** | **360 alerts → 9 incidents; 7/9 faults detected, 0 split, 3 incidents with no fault in the key, top suspect right 5/9** |
| 12 | `uv run pytest -q` (agent, runner) | | 60 passed + 1 skipped; 28 passed |
| 13 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

**Per fault (step 11):** ✅ delay-catalog (top suspect mongo → owner catalog), ✅ bad-deploy-catalog-crash (catalog), ✅✅✅ bad-deploy-catalog-errors (catalog; the 11:10 and 11:20 runs merged into one incident), ❌ partition-catalog-mongo (gateway first, catalog second, mongo third), ❌ pod-kill-catalog (orders first: the 5.2 services were noisy right after their rollout), ❌❌ cpu-stress-gateway (no incident; it barely affects customers, journal 019).

## 👀 What we observed, and what it means
- **91 → 1**: the noisiest event of the day became one incident with the right first suspect, by time grouping plus "problems flow upward".
- **Detectors combined catch far more**: 7/9 faults, where the forest alone caught 2/9 and the baseline alone misses the crash release. Each detector sees a different kind of failure.
- **Volume isn't evidence**: the gateway has a log pattern per route, so it accumulates "distinct" evidence and wins (catalog↔mongo partition). The fix is to weigh kinds of evidence, not counts; not done here, because tuning on these 9 faults would be overfitting.
- **Unplanned events are incidents too**: the 5.2 rollout (11:43-12:23) produced 3 incidents that aren't in the answer key, and its noise stole the top suspect from a pod kill. Real systems have change events; the correlator should know about deploys (we have `telemetry.deploys`).
- **Old data is harder**: before today's logging fix, messages had ids and tracebacks; queries had to mask and trim to work at all.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Loki 400 "maximum number of series (500)" | Messages before the logging fix contained ids | Mask ids in `msg` before grouping |
| Grafana 502 "timeout awaiting response headers" | Long, busy ranges | Slice the queries; select `level` as a label; retry once |
| Loki `ResourceExhausted … message larger than max` | Error lines with full tracebacks, thousands per page | Return only `msg` + `error` per line (`line_format`, `keep`) |
| `FileNotFoundError` in incident-eval | The correlator had failed and my `grep` hid its error | Look at the tail of a failing command, not a filtered view |

## 🤔 Decisions made
- [ADR-0028](../decisions/0028-correlator.md): time grouping (5 min quiet) in Redis sorted sets, topology-based ranking (victims ×0.3, depth bonus, mentions ×2), static dependency graph, grading in the runner.

## ✅ Check your understanding
1. During the Redis outage the gateway had 738 "rate limiter unavailable" lines. Why wasn't it the top suspect?
2. Why did the catalog↔mongo partition put the gateway first, and why didn't we just fix the weights?
3. What's the trade-off in the 5-minute quiet window?

<details><summary>Answers</summary>

1. Evidence counts kinds of findings, not lines, and the gateway depends on cart and Redis, which also had evidence: the victim rule cut its score to 0.3×. The error texts named Redis ("connecting to redis"), which added mention evidence to Redis.
2. The gateway logs one pattern per route, so a shop-wide failure gives it many distinct patterns. Changing weights after looking at these 9 faults would tune the correlator to this test; improvements must be judged on a held-out set.
3. Too long merges separate faults (two bad deploys 10 min apart became one incident); too short splits one intermittent fault into several.
</details>

## 💼 Interview talking points
- "I built an alert correlator: the noisiest outage of the day, 91 alerts from three detectors, became one incident with Redis as the top suspect."
- "Combining a seasonal baseline, an Isolation Forest and log-pattern detection caught 7 of 9 graded faults, against 2 of 9 for the forest alone."
- "I measured the correlator against an answer key and kept its weaknesses visible instead of tuning on the test: volume bias toward the gateway, and noise from unrelated rollouts."

## ❓ Open questions / revisit later
- Weigh kinds of evidence (per detector) instead of distinct patterns; dampen the gateway's per-route patterns.
- Feed deploy events (`telemetry.deploys`) to the correlator: "a release went out 1 min before" is strong evidence (and explains rollout noise).
- A rollout-state detector (crash releases).
- Run the correlator live (consume the detectors' alerts, in-cluster) and page the agent with the incident and its suspects (Phase 7).

## ⏭ Next step
7.1 — Traces + service-graph tools for the agent: separate the cause from downstream symptoms.
