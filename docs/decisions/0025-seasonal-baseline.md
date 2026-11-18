# 0025 — Seasonal baseline: per-slot median/MAD over 6 earlier days, clock-aligned season, Prometheus first

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 6.1: a detector that flags injected latency but ignores normal peaks. The shop's traffic follows a 10-minute simulated day. Telemetry is in Prometheus (2 days) and, since 5.3, in Kafka (2 h, metric types lost).

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Model | **Seasonal profile: 20 slots per day, robust z (median, 1.4826×MAD), floors, 2-of-3 rule** | Holt-Winters / STL decomposition; Prophet; a static threshold | Explainable in one paragraph, no dependencies, robust to past incidents; Isolation Forest comes in 6.2 |
| History | **The same slot ±1 in the previous 6 days; nothing from the current day** | All history; rolling window | No look-ahead; adapts if the rhythm drifts |
| Season alignment | **Wall clock: the shoppers' simulated day now follows the clock (loadgen 0.3)** | Detect the phase; the shoppers' start time | A real shop's day follows the clock; a pod restart no longer shifts the rhythm |
| Data source | **Prometheus range queries** (backtest + a 30 s `watch`) | Kafka `telemetry.metrics` | Metric types (histograms) are lost in the Kafka stream (journal 022); Prometheus computes p95 correctly. The detector core takes plain (t, value) lists, so the source can change |
| Signals | **gateway rps (down), 5xx ratio (up), p95 of gateway / catalog / cart / orders (up)** | Every metric | The customer-facing RED signals plus each backend's latency (where faults show) |
| Threshold | **z > 4, 2 of the last 3 points (30 s step)** | z > 3; single point | Few false alarms on 2 h 20 min of normal data; detection within ~1 min |
| Where it runs | **On the Mac, as a CLI (backtest / watch)** | A pod in ns `pagerless` | Learn and measure first; it becomes a service with the correlator (6.4) |

## Decision
As above.

## Consequences
- ✅ Traffic: 0 false alarms where a static "< 5 req/s" fired 71 times (every night).
- ✅ It caught an incident we didn't inject (the Mac throttling at 2 % battery).
- ⚠️ Needs 3 earlier days (30 min) before it judges anything; after the 0.3 rollout the old rhythm doesn't line up.
- ⚠️ Precision/recall against the answer key is measured in 6.2.
