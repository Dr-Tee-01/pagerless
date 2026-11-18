# 0021 — First eval: grader-side harness, symptom alerts, seeded plan, spaced runs

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 4.4 needs an accuracy number for the investigator over 10 runs, graded against `sre_bench.ground_truth`, on the Gemini free tier, without the agent ever reaching the answer key.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Where the harness lives | **In the runner (grader side): `runner/evaluate.py`, `python -m runner eval`** | In the agent project; a third project | The runner already owns the answer key; the agent stays clean |
| Agent invocation | **Separate process: `uv run --directory pagerless python -m pagerless.agent --out <file> "<alert>"`** | Import the agent in-process | Nothing but the alert text crosses; no shared memory or credentials |
| Alert | **Symptom per scenario: 5xx / p95 latency / rollout not progressing** | One generic alert; the scenario description | Realistic (monitoring pages on symptoms); never the cause |
| Eval set (v1) | **6 scenarios that would page**: error-spike release, crash release, partition catalog↔mongo, partition cart↔redis, delay catalog, CPU stress gateway | All 10 | Pod kills / catalog CPU stress barely affect customers (nothing would page); the leak needs longer to OOM. All join SRE-Bench |
| Plan | **Seeded shuffle, every scenario once per round** | Fully random | Reproducible; balanced coverage |
| Timing | **Fault 300 s, page 45 s after injection, 780 s spacing after recovery** | Back-to-back | Spacing longer than the tools' look-back windows (journal 018) |
| Grading | **Exact match on fault_type and root_cause_service; "both" is the headline** | LLM-as-judge; free text | Deterministic, cheap |
| Storage | **`sre_bench.agent_results` (run_id-joined), with models, prompt hash, tokens, timings and the full trail** | Files | Queryable next to the answer key; `eval-report` re-reads it |

## Decision
As above. `runner eval-report [--prompt <hash>]` prints accuracy from stored results.

## Consequences
- ✅ One command produces a comparable, stored number per prompt version.
- ⚠️ 10 runs ≈ 3 h and ~110 free-tier requests; noise of ±15 points.
- ⚠️ The "rollout not progressing" alert names catalog (as a real rollout alert would): that scenario tests the type, not the service.
- ⚠️ Prompt fixes made after looking at eval failures risk overfitting: only general rules allowed; a held-out set comes with SRE-Bench.
