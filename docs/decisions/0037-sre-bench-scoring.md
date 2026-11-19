# 0037 — SRE-Bench scoring: 36 seeded runs on the free tier, baselines, Wilson intervals, correlator MTTD, verified MTTR

**Date:** 2026-11-19 · **Status:** Accepted

## Context
Step 9.2 asked for a report over 200 runs. 200 runs ≈ 2,000 LLM calls and ~43 h of cluster time. The user chose the free tier with fewer runs (2026-11-19).

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Size | **36 runs = the 12 scenarios that page × 3**, batches of ~12 over days | 200 on a paid tier; 16 × 3 incl. scenarios nobody would be paged for | The user's budget choice; pod kills / catalog CPU / the slow leak cause no customer-visible symptom, so paging for them would be a fake alert |
| Plan | **Seeded, stored with the bench id, resumable** | Random per batch | Batches across days stay one balanced exam |
| Uncertainty | **95 % Wilson intervals** | Bare percentages | n = 36: one run ≈ 3 points |
| Baselines | **"blame the last rollout" (30 min) and "always most common"**, from a snapshot at page time | None; random | Strong, realistic, free; red herrings expose the first |
| Detection | **Correlator over the bench period** → MTTD + top-1/top-3 | Detectors per run | One offline pass, no LLM, the real step-6 pipeline |
| Repair | **`--remediate auto`**, MTTR only where the guard's action was verified | Runner removes every fault | Measures Pagerless, counts escalations honestly |
| Infra failures | **Not counted, batch stops** | Count as wrong | No key/quota is the harness, not the agent |
| Worktree | **Clean worktree + symlink to the repo `.env`** | Copy the key | Evals never run edited code; the key is never copied or printed |

## Consequences
- ✅ End-to-end smoke test: 1 run graded, report + charts generated.
- ⚠️ 36 runs: differences under ~15 points between agent versions are within noise.
- ⚠️ MTTD resolution ≈ 30 s (detector slots).
- ⚠️ Bad releases re-use old ReplicaSets, so the guard often asks for approval: in the bench that counts as "escalated", not repaired.
