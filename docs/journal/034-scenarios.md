# 034 — SRE-Bench scenarios: 12 faults, red herrings, negatives, and what "reproducible" really means

**Date:** 2026-11-19 · **Roadmap step:** 9.1 · **Branch:** `step/9.1-scenarios` · **Who ran it:** Claude ran every command; all logged below · **LLM:** none

## 🗺 You are here
```
✅ Phase 8 (M5): Pagerless fixes things safely
▶ Phase 9: SRE-Bench → M6 "proven with numbers"
   ✅ 9.1 scenarios (the exam questions)   ← this entry
      9.2 scoring (sit the exam, mark it, compare with baselines)
      9.3 iterate (what helped, by how much)
```
**Analogy:** a driving test. Different situations (parking, motorway, night), trick situations (a parked car indicating: don't react), a "nothing is wrong" question, and the same route for every candidate.

## 🎯 Goal
All 12 failure scenarios, plus red herrings and negative tests. Done when: each scenario is reproducible.

## 🧠 Concepts learned
- **Benchmark design: coverage, red herrings, negative tests, reproducibility fingerprints** → [concepts/36-benchmark-design.md](../concepts/36-benchmark-design.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `chaos/runner/runner/scenarios.py` | `delay-cart`, `partition-cart-catalog` (→ 12 faults, every fault type ≥ 2×); `Decoy` (innocent restart/scale 120 s before); `NoFault` (negative tests); 2 red herrings, 2 negatives → 16 scenarios; `FAILURES`, `NEGATIVES` |
| `runner/run.py` | runner 0.3: `NoFaultFault`, `DecoyChange` (always undone in `finally`), decoy in the answer key; bad-release cleanup skips its rollback if Pagerless already rolled back |
| `runner/repro.py` | `repro` (N runs, impact fingerprints, results after every scenario), `rescore` (re-apply the current fingerprint to saved impacts), fingerprint v1 → v2 → v3 |
| `runner/prom.py` | `not_ready_seconds`: how long some shop pod was not ready (15 s samples) |
| `runner/evaluate.py` | alerts for the 6 new scenarios; `run_agent(agent_args)`, `one_run(on_paged)` (used by 9.2) |
| `runner/__main__.py` | `validate` covers decoys + negatives; `repro`, `rescore` |
| tests | `test_scenarios.py` (12 faults, decoys innocent, vocabulary covers every answer, alerts, fingerprints), plan test generalised → 45 passed |
| ADR-0036, concept 36 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git checkout -b step/9.1-scenarios`; `python -m runner list`; read `scenarios.py`, `prompts.py` | What exists | 10 scenarios; the agent's vocabulary already has `none` / `unknown` |
| 2 | Write decoys, negatives, 2 faults; `python -c "…len(SCENARIOS)…"` | | 16 scenarios; 12 failures; 2 negatives; 3 with a decoy |
| 3 | `uv run python -m runner validate` | Server-side dry run of everything | all 16 accepted, decoy targets exist |
| 4 | `uv run pytest -q` | | 1 failed: the eval-plan test assumed 6 scenarios per round → generalised → 40 passed |
| 5 | `git commit` (WIP); `git worktree add --detach …/wt-repro91 HEAD` | Run from a clean copy (journal 019) | clean |
| 6 | 06:11 `caffeinate -i uv run python -u -m runner repro --runs 2` (worktree, background) | **The done-when test**: every scenario twice, no agent | 2 h 31 min; **v1: 9/16 reproducible** |
| 7 | (during the batch) read each "❌" run's impact | Why different? | pod kills + bad-deploy-errors: `not_ready` (a few-second blip, 30 s sampling); partitions with cart: `slow` included `orders` once (a checkout happened); partition-cart-catalog and the leak: errors 4.3 % vs 8.1 % and 4.4 % vs > 5 % (the 5 % band edge; traffic mix differs by time of day) |
| 8 | Fingerprint v2 + `rescore`; `python -m runner rescore bench/results/repro-20261119T0611.json` | Re-score the SAVED impacts | **v2: 15/16**; left: bad-deploy-catalog-errors (`not_ready` blip during the rollout, with errors) |
| 9 | `not_ready_seconds` in `prom.impact`; fingerprint v3 (≥ 30 s); try the query | Measure the duration instead of tweaking a rule | query works (1 sample in the last 10 min) |
| 10 | Commit; move the worktree; 08:48 `repro bad-deploy-catalog-errors pod-kill-catalog --runs 2` | Check v3 on fresh runs | pod-kill-catalog: not-ready 15 s / 15 s → ✅ (v3 handles the blip); **bad-deploy-catalog-errors: not-ready 15 s / 30 s → ❌** (the rolling update's readiness window lands on the 2-sample threshold); errors identical. Battery 22 % → no bench today |
| 11 | `./scripts/check-secrets.sh`; commit; merge | | exit 0 |

## 👀 What we observed, and what it means
**Most "irreproducible" scenarios weren't.** v1 said 9/16. Every one of the 7 differences was the *measurement* catching or missing something, not the failure behaving differently:
- **A blip shorter than the sampling interval** (a pod not-ready for 3 s, sampled every 30 s) appears in some runs only.
- **Bystanders depend on traffic.** `orders` only slows if a fake shopper happens to check out during a cart partition.
- **A threshold in the middle of the natural spread.** The share of failing requests depends on what shoppers are doing at that simulated time of day (4.3 % vs 8.1 % for the same partition). A 5 % band edge cut right through it.

**How I fixed it, and the trap I avoided.** The raw impacts were saved, so I could re-score without re-running (v2: 15/16). For the last one I could have tweaked the rule once more until it said 16/16. That would make "reproducible" mean "passes my test". Instead I measured the thing directly: how long pods were not ready. Then I re-ran fresh, which is the only honest check of a new measurement. The fresh runs confirmed v3 for pod kills (15 s both times: a blip, not an outage). For the bad release they showed something more interesting: the new pod of a rolling update is not ready for 15–30 s, and that window lands exactly on my "≥ 30 s" line. I stopped there. **Final: 15 of 16 reproducible**, and the 16th reproduces its *failure* (errors from the release while health checks pass); only the normal rollout readiness window varies by one sample. Moving the threshold once more would have made it 16/16 and meant nothing.

**Lesson for 9.2:** accuracy differences of a few points between agent versions will be inside this kind of noise. That's why 9.2 reports confidence intervals.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Eval-plan test failed | Hard-coded 6 scenarios per round | Use `len(EVAL_SET)` |
| v1 fingerprint: 7/16 "irreproducible" | Sampling blips, traffic-dependent bystanders, band edge | v2 (re-scored from saved data), v3 (measured not-ready duration) |
| Bad-release cleanup would fail after a Pagerless rollback | The good ReplicaSet got a new revision number | Skip if the good image is already running |

## 🤔 Decisions made
- [ADR-0036](../decisions/0036-sre-bench-scenarios.md): two new faults inside the vocabulary, decoys, negatives, coarse fingerprints, results saved after every scenario.

## ✅ Check your understanding
1. Why does SRE-Bench need negative tests?
2. A scenario "differs in not_ready" between two runs. Name two possible reasons, only one of which is a real difference.
3. Why re-run after changing the fingerprint, when re-scoring saved data is free?

<details><summary>Answers</summary>

1. An agent that always names a culprit would look perfect on faults only. Negatives check that it can say "nothing is wrong", which matters because Phase 8 acts on its answers.
2. Real: the failure sometimes takes pods out of service and sometimes not. Artifact: a few-second not-ready blip that 30 s sampling catches only sometimes. Measuring the duration tells them apart.
3. Re-scoring can only apply rules to data you already have. A new *measurement* (not-ready seconds) didn't exist in the old runs, and a rule tuned on the same data it's judged on proves little. Fresh runs test it honestly.
</details>

## 💼 Interview talking points
- "My SRE benchmark has 12 fault scenarios, red herrings (an innocent restart just before the real fault) and negative tests (alerts with nothing wrong), all with a closed answer key the agent can't read."
- "I checked reproducibility with impact fingerprints. The first version called 7 of 16 irreproducible, but every difference was the measurement: sampling blips, traffic-dependent bystanders, a threshold in the middle of the natural spread. I fixed the measurement, not the scenarios, and re-ran instead of tuning rules on the same data."

## ❓ Open questions / revisit later
- Faults in orders / payment / Kafka (needs the agent's vocabulary + a tool review).
- Decoys that look like faults (an innocent ERROR log spike).

## ⏭ Next step
9.2 — Scoring: a 48-run SRE-Bench on the free tier over several days (choice made: fewer runs instead of paid), with baselines, MTTD/MTTR and confidence intervals.
