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
| Detection | **Correlator per fault run, only inside the kept telemetry (48 h)**; others "not measured" → MTTD + top-1/top-3 | One pass over the whole bench period | The bench took 5 days; one pass needs telemetry that was already deleted, and counting those runs as misses would grade a storage setting |
| Repair | **`--remediate auto`**, MTTR only where a verified action followed a **correct** diagnosis; actions after a wrong one counted separately | MTTR over every completed action | 7 of 8 completed actions followed a wrong diagnosis: "completed" isn't "fixed" |
| Infra failures | **Not counted, batch stops** | Count as wrong | No key/quota is the harness, not the agent |
| Worktree | **Clean worktree + symlink to the repo `.env`** | Copy the key | Evals never run edited code; the key is never copied or printed |

## Consequences
- ✅ End-to-end smoke test: 1 run graded, report + charts generated.
- ⚠️ 36 runs: differences under ~15 points between agent versions are within noise.
- ⚠️ MTTD resolution ≈ 30 s (detector slots).
- ⚠️ Bad releases re-use old ReplicaSets, so the guard often asks for approval: in the bench that counts as "escalated", not repaired.
- ✅ Final (2026-11-24, journal 035): agent 21/36 = 58 % (42–73 %) vs 25 % for both baselines; red herrings 4/6 vs 0/6 for "blame the last rollout"; correlator top-1 7/9; 1 real fix, 7 actions after wrong diagnoses.
- ⚠️ Detection measured on 9 of 30 fault runs (48 h retention): next bench, correlate after every batch.
