# 019 — The first eval: how often is Pagerless right?

**Date:** 2026-11-18 · **Roadmap step:** 4.4 · **Branch:** `step/4.4-first-eval` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier (`gemini-3.1-flash-lite`), user's choice

## 🗺 You are here
```
Phase 4: Agent v0, diagnose only → 🎯 M3 MVP
   ✅ 4.1 LLM fundamentals
   ✅ 4.2 agent tools
   ✅ 4.3 investigation loop
   ✅ 4.4 first eval: accuracy over 10 runs against the answer key   ← this entry  → 🎯 M3 reached
Phase 5: Kafka (next)
```
**Analogy:** in 4.3 the doctor diagnosed four patients and we were impressed. An eval is the medical board's exam: many patients with known diagnoses, marked automatically, one score at the end, and the score is written next to the textbook edition the doctor studied from (the prompt hash).

## 🎯 Goal
A script that injects a failure, pages the agent with a symptom alert, and grades its report against `sre_bench.ground_truth`. Done when: an accuracy number is printed for 10 runs.

## 🧠 Concepts learned
- **Evals: grader/agent separation, symptom alerts, reproducible seeded plans, spacing, versioning the prompt, reading accuracy per scenario and per field, overfitting** → [concepts/21-evals.md](../concepts/21-evals.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `chaos/runner/runner/evaluate.py` | The harness: `plan()` (seeded shuffle), `one_run()` (runner thread injects; on injection + 45 s the agent is paged in a **separate process**; grade; store), `run_eval()`, `print_summary()`, `prompt_version()` (12-char hash of `prompts.py`), `code_version()` (git commit + "had uncommitted edits") |
| `runner/__main__.py` | `eval --runs N --seed S` and `eval-report [--prompt <hash>]` |
| `runner/store.py` | `agent_results_collection()` → `sre_bench.agent_results` (joined to the answer key by `run_id`) |
| `runner/run.py` | `run_scenario(..., on_injected=...)` so the eval knows when to page |
| `pagerless/src/pagerless/agent/__main__.py` | `--out <file>`: the agent writes its full trail where the grader can read it |
| `pagerless/src/pagerless/tools/k8s.py` | Ages as text ("18h 10m ago") next to the seconds |
| `pagerless/src/pagerless/agent/prompts.py` | Rule: a release is a suspect only if it went out minutes before the symptoms; not-ready pods do not mean a release happened |
| `tests/test_evaluate.py` | Plan, grading, code version, skipped runs in the summary |
| ADR-0021, concept 21 | Why the harness is built this way |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/4.4-first-eval` | Branch | |
| 2 | Write `evaluate.py`, `eval`/`eval-report`, agent `--out`; `uv run pytest -q` (runner) | Harness, offline tests | 24 passed; WIP commit `e60fe45` |
| 3 | 💥 `uv run python -m runner eval --runs 1 --seed 1` (prompt `1fb76f3a37b4`) | One live round to check the harness end to end | Harness worked. ❌ `partition-cart-redis` answered **`bad_deploy → cart (release cart:0.7)`**, 177 s, 39,919 tokens |
| 4 | Read the trail | Why? | `cart:0.7` had been released **18 h** earlier; the tool said `last_change_s_ago: 65,400` and the model didn't turn that into "hours ago". Not-ready cart pods (Redis unreachable) made it look like a broken rollout |
| 5 | `tools/k8s.py`: `human()` → `"last_change": "18h 10m ago"`; prompt rule on release timing (general, not scenario-specific); tests | 🔧 | pagerless 41 passed, 1 skipped; commit `cbaebde`; prompt now **`f1438af0d1e5`** |
| 6 | 💥 same 1-run eval again | Recheck | ✅ `network_partition → cart (network: cart <-> redis)`, conf 0.85 |
| 7 | 💥 `uv run python -u -m runner eval --runs 10 --seed 2` in the background (07:40 UTC; log in the scratchpad) | **The 10-run eval** | Plan: partition-cart-redis, delay-catalog, partition-catalog-mongo, cpu-stress-gateway, bad-deploy-catalog-crash, bad-deploy-catalog-errors, partition-catalog-mongo, bad-deploy-catalog-errors, delay-catalog, cpu-stress-gateway. Finished 10:18: **4/7 graded runs right; runs 5, 6, 8 never ran** |
| 8 | `grep -n -A4 "run cb3dcbe1" eval10.log`; `stat runner/scenarios.py`; `runner.k8s.deployment_state('catalog', ...)` | Why were 3 runs missing? | The runner's start gate raised *"catalog is not on pagerless/catalog:0.10"*: I had bumped the known-good version in `scenarios.py` (for the logging fix) **one minute before** the eval started, so the eval loaded the new value while the cluster still ran `0.9`. The error was returned but never printed |
| 9 | `git worktree add --detach <scratchpad>/wt-eval cbaebde`; `.env` symlinked in; `rerun3.py` calls `evaluate.one_run()` for the 3 skipped runs with the same timings and 780 s spacing | Re-run only the missing runs **on exactly the committed code** | Same prompt hash `f1438af0d1e5` printed. (First try: `ModuleNotFoundError: runner`, fixed with `PYTHONPATH`) |
| 10 | Prometheus: the agent's own p95 query at 08:36–08:42 | Why did both CPU-stress runs answer `none`? | Gateway p95 went from **23 ms to ~80 ms**: the "p95 above 1 s" alert **was not true**. One gateway pod sat at its 0.5-core limit, but customers barely noticed |
| 11 | Read the `delay-catalog` run 2 trail | Why `cpu_saturation`? | Step 8 queried `container_cpu_cfs_throttled_periods_total` **without `rate()`**: a counter that only grows since the pod started, read as "lots of throttling" |
| 12 | `agent_results`: stop reason per run | | **All 7 graded runs** stopped at the 10-step limit and were forced to answer |
| 13 | `evaluate.py`: print and summarise runs that never ran; store `code: {commit, dirty}` and warn when the code is dirty; 2 tests | 🔧 Harness can't hide a skipped run again | 26 passed |
| 14 | 💥 `PYTHONPATH=… uv run python -u rerun3.py` in the background (10:20-11:17 UTC) | The 3 skipped runs, on commit `cbaebde` | ✅ crash → `bad_deploy → catalog (release catalog 0.9.3)`; ✅✅ errors → `bad_deploy → catalog (release catalog 0.9.2)`, all conf 1.0, 27-61 k tokens, answered ~60 s after the release, **finished on their own** (no step cap) |
| 15 | `uv run python -m runner eval-report --prompt f1438af0d1e5` | The number | Over **11** stored runs for this prompt (the 10 + the check run in #6): 8/11. The 10-run eval alone: **fault_type 7/10, service 8/10, BOTH 7/10 (70%)**; median 50,226 input tokens (max 96,721); median answer 72 s after injection |
| 16 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

**Free-tier usage:** about 110 requests on `gemini-3.1-flash-lite` today across 4.4, none refused.

## 👀 What we observed, and what it means
**The headline: 7 of 10 right (70%)**: right fault type 7/10, right service 8/10. With ±15 points of noise on 10 runs, that means "roughly two out of three", not "exactly 70%".

| Scenario | Alert | Runs | Right | What the agent said when wrong |
|---|---|---|---|---|
| partition-cart-redis | 5xx | 1 | 1 | |
| partition-catalog-mongo | 5xx | 2 | 2 | |
| delay-catalog | p95 latency | 2 | 1 | `cpu_saturation → catalog`: right service, read a raw counter as a rate |
| cpu-stress-gateway | p95 latency | 2 | 0 | `none → none` (conf 1.0 and 0.9): the alert was false, the agent didn't look at CPU |
| bad-deploy-catalog-errors | 5xx | 2 | 2 | |
| bad-deploy-catalog-crash | rollout stuck | 1 | 1 | |

- **Network faults are mostly solid** (partitions 3/3, delay 1/2). The 4.3 rules (slow-but-successful = latency, nothing gets through = partition; check when evidence happened) held up.
- **The CPU-stress misses are mostly the eval's fault.** The scenario does not produce the symptom we page on (p95 rose to ~80 ms, not above 1 s). A real monitoring rule would never have fired. Lesson: **an alert must be true when it is sent.** Phase 6's detectors will produce real alerts; until then this scenario is graded but known to be unfair. Still, a careful SRE would have noticed one gateway pod pinned at its CPU limit, and the agent never asked about CPU: that part is a real miss.
- **Confident and wrong is the worst kind of wrong.** `none` with confidence 1.0 on a live fault. Calibration (confidence that matches accuracy) is something to measure in SRE-Bench.
- **Bad releases are easy (3/3, confidence 1.0, ~60 s):** the deploy history names the new image minutes before the symptoms.
- **Every non-deploy investigation (7/7) hit the 10-step cap** and was forced to answer; the deploy ones finished on their own. The agent doesn't plan for a budget, so it sometimes answers before checking CPU at all. Two general fixes for the next prompt version: tell it its budget, and "counters (`*_total`) only mean something inside `rate()`".
- **Cost:** median ~50 k input tokens per investigation, max ~97 k; the agent answers ~60-130 s after the fault starts (paged at +45 s).
- **We didn't tune the prompt during the eval.** Changing it now would make a new system (new hash) and a new eval; both fixes above are general domain rules, so they are fair game for v2, measured on the same seeded plan.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Round 1: `bad_deploy → cart` for a Redis partition | Release time given only as seconds (65,400); model treated an 18 h old release as fresh; not-ready pods looked like a bad rollout | Human-readable ages; general prompt rule on release timing |
| 3 of 10 runs never ran, silently | I edited the runner's known-good catalog version in the working tree 1 min before the eval started; the gate refused, the error wasn't logged | Re-ran the 3 runs from a clean `git worktree` of the committed code; harness now logs skipped runs and records `code.commit` / `code.dirty` |
| `ModuleNotFoundError: No module named 'runner'` | A script outside the project doesn't have the project on Python's path | `PYTHONPATH=<worktree>/chaos/runner` |
| cpu-stress-gateway graded with a false alert | The eval set assumed CPU stress would push p95 over 1 s; it reaches ~80 ms | Documented; real alerts come with Phase 6 detectors |

## 🤔 Decisions made
- [ADR-0021](../decisions/0021-first-eval.md): grader-side harness, agent in a separate process, symptom alerts, seeded plan, 780 s spacing, exact-match grading, results in `sre_bench.agent_results`.
- Missing runs are re-run on the **same commit** rather than restarting the whole 3-hour eval (same prompt, same code, same timings; only the clock differs).
- Prompt v2 fixes are written down, not applied, in this step: one eval per prompt version.

## ✅ Check your understanding
1. Why did we re-run the 3 missing runs from a `git worktree` instead of the normal folder?
2. The agent answered `none` with confidence 1.0 during CPU stress. Name the two separate problems in that sentence.
3. Why is `container_cpu_cfs_throttled_periods_total` misleading without `rate()`?

<details><summary>Answers</summary>

1. The normal folder had uncommitted edits (the next step's version bump). The worktree is a clean copy of the exact commit that produced the other 7 runs, so all 10 results come from the same code and prompt.
2. (a) The eval sent an alert that wasn't true (p95 ~80 ms, not > 1 s): unfair test. (b) The agent was certain it had found nothing, while one pod sat at its CPU limit: overconfidence and an incomplete investigation.
3. A `_total` metric is a counter: it only grows from when the pod started, so its raw value says "a lot has happened, ever", not "a lot is happening now". `rate(x[1m])` turns it into "per second, over the last minute".
</details>

## 💼 Interview talking points
- "I measured my agent instead of demoing it: a grader-side harness injects real faults on Kubernetes, pages the agent with a symptom-only alert, and grades its root-cause report against an answer key. First result: **7 of 10 right (70%)**: right fault type 7/10, right service 8/10."
- "The eval found bugs in the eval itself: one scenario's alert was never true, and a working-tree edit silently skipped three runs, so results now carry the git commit and a dirty flag."
- "I resisted tuning the prompt on the test set: fixes must be general SRE rules (rate() on counters, release timing), and each prompt version gets its own score."

## ❓ Open questions / revisit later
- Prompt v2 (budget awareness, `rate()` on counters, check CPU when latency is the symptom): re-run seed 2 and compare.
- Make alerts true by construction (Phase 6 detectors), or check the alert condition in Prometheus before paging.
- Store tool results (not just their sizes) in the trail, so evidence can be graded later (SRE-Bench).
- Is 10 steps the right cap? Measure accuracy vs cap vs tokens.

## ⏭ Next step
Roll out the logging fix (crash lines keep request/trace ids, catalog 0.10), then **5.1 — Kafka on Kubernetes with Strimzi**.
