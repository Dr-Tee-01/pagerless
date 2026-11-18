# 0028 — Correlator: time grouping in a Redis sorted set, topology-based suspect ranking

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 6.4: group the alerts of the baseline, Isolation Forest and log-pattern detectors into incidents with ranked suspects ("50 alerts → 1 incident"). One Redis outage produced ~90 alerts across cart, gateway and orders.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Grouping | **Time: join the open incident if within 5 min of its last alert** | Fixed windows; clustering; topology-connected components | Simple, explainable; faults here are minutes long and ≥ 10 min apart |
| State | **Redis sorted sets** (local compose Redis db 2; keys `pagerless:corr:<run>:…`, 24 h TTL) | In-memory dict; MongoDB | The roadmap's sliding-window lesson; survives restarts; shareable; not the shop's Redis (a chaos target) |
| Ranking | **Distinct evidence + mentions ×2, victim ×0.3 if a dependency has evidence, depth bonus** | Graph PageRank; learned weights | Encodes "problems flow upward" in 3 lines; no training data to learn weights from yet |
| Topology | **Static `DEPENDS_ON` in code** | Discover from traces (Tempo service graph) | Small and known; discovery later |
| Vocabulary | **Components (redis/mongo/kafka) map to their main user for grading** (redis→cart, mongo→catalog, kafka→orders) | Extend the answer key | Keeps the 3-service answer key |
| Grading | **runner `incident-eval`**: faults detected, split, false incidents, top suspect | — | Grader/detector separation |

## Decision
As above.

## Consequences
- ✅ Redis outage: 91 alerts → 1 incident, redis first. Morning: 360 alerts → 9 incidents, 7/9 detected, 0 split, top suspect 5/9.
- ⚠️ Volume bias: the gateway has a log pattern per route and wins by count (partition catalog↔mongo ranked gateway first).
- ⚠️ Noise from unrelated changes (the 5.2 rollout) becomes incidents and can steal the top suspect (pod kill → orders).
- ⚠️ Not tuned on these faults on purpose (overfitting); improvements need a held-out set (SRE-Bench, Phase 9).
