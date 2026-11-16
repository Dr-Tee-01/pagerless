# 0004 — Build the diagnose-only MVP before adding Kafka

**Date:** 2026-11-16 · **Status:** Accepted

## Context
The final architecture streams all telemetry through Kafka. But Kafka is the hardest piece to learn and operate, and long projects die when nothing demo-able exists for weeks.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| Kafka first, "properly" | Final architecture from day one | 6+ weeks before anything visibly works; motivation risk |
| **MVP first: agent queries Prometheus/Loki directly; Kafka in Phase 5** | Working demo by week 6 ("break it → AI explains it"); learn one hard thing at a time | Some code gets refactored when Kafka arrives |

## Decision
Agent v0 (Phase 4) reads telemetry **directly** from Prometheus, Loki and the Kubernetes API. Kafka arrives in Phase 5 for app events and the telemetry pipeline, and the detectors/correlator (Phase 6) are built on top of it.

## Consequences
- ✅ Milestone M3 (the MVP demo) lands at ~week 6.
- ✅ When Kafka arrives you'll *feel* the problem it solves (fan-out, replay, decoupling) — better learning.
- ⚠️ Agent tool functions should be written against small interfaces so switching data sources later is easy.
