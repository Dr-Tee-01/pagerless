# 0038 — Step 9.3 ablation: one general prompt change, same scenarios, partitions as controls

**Date:** 2026-11-24 · **Status:** Accepted

## Context
SRE-Bench (journal 035) showed a consistent pattern: right service, wrong kind of slowness (delay → partition 3/3, delay → CPU 4/6). Free tier: ~12 runs a day.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Change | **Two general rules in the method** (share of failed calls decides slow vs cut; CPU = usage at the limit + throttling above its own baseline, network = waiting in the caller's span) | Scenario hints; new tools; a bigger model | General SRE knowledge, no answer-key leak (test-guarded), free |
| Exam | **7 scenarios × 3 = 21 runs**: the 3 delays + CPU gateway (targets) and the 3 partitions (controls) | All 36; only the targets | Fits ~2 days of quota; controls catch a rule that turns real partitions into "latency" |
| Comparison | **v1 = the same scenarios from the 9.2 bench**, Wilson intervals, per scenario | Re-run v1 | Same prompt/commit already graded; saves 21 runs |
| Scope | **One change per version**; the "cleanup rollback read as a release" problem → v3 | Fix both now | Attribution |

## Consequences
- ⚠️ v1's runs are from other days and conditions (batch effects, journal 035); the interval absorbs some of it.
- ⚠️ 21 runs: only large differences are conclusive.
- ✅ Result (2026-12-05, journal 036): v1 9/21 = 43 % → v2 14/21 = 67 % on the 7 scenarios; v3 5/8 on its 4 (clear cuts 4/4). **v3 ships**: its slow/cut rule says how to measure (count successful calls), it keeps v2's CPU rule, and the v2–v3 difference is within noise.
- ⚠️ partition-cart-catalog stays 0–1/3 in every version (debatable answer key).
