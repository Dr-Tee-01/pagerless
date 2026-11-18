# 0027 — Log patterns: structured msg first, Drain3 for error text and plain-text logs, Loki as the source

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 6.3: detect "new or suddenly frequent log patterns", e.g. a `Connection refused` burst. The shop writes ~2,000 lines a minute; our services log constant messages with variables in fields (step 2.2).

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Templating | **`app · level · msg` for structured lines; Drain3 0.9.11 for the `error` field and plain-text logs** | Drain on every raw line | Drain merged `-> 200` with `-> 500`; our msgs already are templates |
| Library | **drain3 0.9.11** (last release 2022) | Write Drain ourselves; LogPAI parsers | Standard, small, works on Python 3.12 (tested); ~3 dependencies. Unmaintained: pin it, revisit if it breaks |
| Source | **Loki through Grafana's proxy**: metric query for structured counts, raw lines only for WARNING/ERROR and Redis | Kafka `telemetry.logs` | Server-side counting avoids pulling ~120k lines an hour to the Mac; Kafka is in-cluster only. The stream is for in-cluster detectors later |
| Rules | **new ≥ 3/min, spike ≥ 10× usual and ≥ 10/min**, training = the previous hour | Statistical tests per pattern | Simple, explainable; few lines per pattern make fancier statistics unreliable |

## Decision
As above.

## Consequences
- ✅ Explainable findings ("`cart · ERROR · redis error | ConnectionError … Connection refused.` never seen, ×N").
- ⚠️ A training hour containing the same incident hides it as "known" (then only the spike rule can fire).
- ⚠️ Latency faults produce no new log patterns: logs complement metrics, they don't replace them.
