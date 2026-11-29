# 035 — SRE-Bench scoring: 36 graded runs, baselines, intervals, and what the numbers really say

**Date:** 2026-11-19 → 2026-11-24 · **Roadmap step:** 9.2 · **Branch:** `step/9.2-scoring` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier (flash-lite, fallback 3.5-flash-lite), ~10 calls per run

## 🗺 You are here
```
✅ Phase 8 (M5): Pagerless fixes things safely
▶ Phase 9: SRE-Bench → M6 "proven with numbers"
   ✅ 9.1 scenarios (the exam questions)
   ✅ 9.2 scoring (sit the exam, mark it, compare with baselines)   ← this entry
      9.3 iterate (what helped, by how much)
```
**Analogy:** a weather forecaster's report card. A hit rate means little on its own: you compare it with "tomorrow is like today" (a lazy rule that's often right), say how sure you can be after only 36 days, and check separately how they do on the trick days and the days when nothing happens.

## 🎯 Goal
Run the agent on the SRE-Bench scenarios many times and produce a report: root-cause accuracy with baselines and confidence intervals, MTTD, MTTR, correlator top-k, charts. Done when: report generated for 36 runs (the 12 scenarios that page × 3; free tier, several days: the user's choice instead of 200).

## 🧠 Concepts learned
- **Scoring a benchmark: accuracy with intervals, baselines, MTTD/MTTR, measuring only what you can still measure** → [concepts/37-benchmark-scoring.md](../concepts/37-benchmark-scoring.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `chaos/runner/runner/bench.py` | `bench new` (seeded 36-run plan stored with the bench id), `bench run` (resumable batches; calm-machine gate; infra fail-fast; reset the shop to its baseline size after every run; page-time rollout snapshot for the baseline), `bench report` (per-run correlator windows inside the kept telemetry, Wilson intervals, baselines, MTTD/MTTR, 2 charts, `summary.json`) |
| `runner/store.py`, `runner/k8s.py` | answer key on port **27028**; `port_forward` refuses a port another program already listens on |
| `tests/test_bench.py` | plan, Wilson, baselines, scoring, charts, calm gate, reset; not-measured vs missed; MTTR only after a right diagnosis → runner suite **52 passed** |
| `docs/bench/bench-20261119-0907-s7/` | the report: `README.md`, `accuracy.png`, `per-scenario.png`, `summary.json` |
| ADR-0037, concept 37 | |

## ⌨️ Every command, what it did, what it showed
**Day 1 (2026-11-19): plan, smoke test, batch 1.** All bench commands run from a clean worktree (`git worktree add --detach … HEAD`, `.env` symlinked, never copied).

| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `uv run python -m runner bench new --per-scenario 3 --seed 7` | Fixed, seeded plan | `bench-20261119-0907-s7`, first 48 runs → cut to **36** (only the 12 scenarios that page anyone; pod kills, catalog CPU and the slow leak cause no customer symptom) |
| 2 | `caffeinate -i uv run python -u -m runner bench run … --max-runs 1 --remediate auto` | Smoke test | the agent never started (no `.env` in the worktree) → result removed; **fail fast** added: an infrastructure failure is not counted and stops the batch |
| 3 | `ln -s <repo>/.env <worktree>/.env`; rerun | | 1 run graded ✅ |
| 4 | `uv run python -m runner bench report …` | Pipeline check | report + charts from 1 run; deleted (not a result) |
| 5 | 14:14 `bench run … --max-runs 12 --remediate auto` | Batch 1 | run 2: the playbook scaled gateway to 3 on a wrong diagnosis, and the next runs started from a bigger shop → **reset the shop to its baseline size after every run** |
| 6 | `uptime`, `ps -Ao pcpu,comm -r`, `docker stats --no-stream`, `kubectl describe pod prometheus-…` | Why was run 3 skipped? | Mac load 11 (another project was running), Prometheus probes timing out → batch stopped, shoppers paused |
| 7 | Calm gate (`host_load() < 8` and Prometheus `/-/ready`); restart | | `Authentication failed` from MongoDB |
| 8 | `lsof -nP -iTCP:27018 -sTCP:LISTEN`; `docker ps --format '{{.Names}} {{.Ports}}'` | Who owns 27018? | **another project's MongoDB publishes `0.0.0.0:27018`**: the runner's port-forward lost the race and the password went to another project's database → answer key moved to **27028**; `port_forward` refuses a busy port |
| 9 | Restart → mongo-0 not ready under load; pause shoppers; wait for load 3.6–5.7; `bench run …` 14:55 | Batch 1 for real | 14 runs counted by 18:38 |
| 10 | `grep … guard.jsonl` (run 9) | Why was the rollback refused? | Slow investigation (396 s, quota fallback): the runner had already removed the bad release; the guard saw a rollback TO the remembered bad image → refused (correct) |
| 11 | `pmset -g batt` → 6 % | | stopped; shoppers paused (`kubectl -n loadgen scale deploy/loadgen --replicas=0`) |

**Day 2 (2026-11-20): batch 2.**

| # | Command | What it did | Result |
|---|---|---|---|
| 12 | `pmset -g batt; sysctl -n vm.loadavg; kubectl get nodes; kubectl get podchaos,networkchaos,stresschaos -A` | Pre-flight | healthy, no chaos left, catalog on 0.10; Mac on battery at 100 % |
| 13 | `kubectl -n loadgen scale deploy/loadgen --replicas=1`; wait until gateway rps ≥ 2 (Prometheus API) | Traffic back | 2.2 rps after 42 s |
| 14 | `caffeinate -i … bench run … --max-runs 12 --remediate auto` | Batch 2 | runs 15–16 ✅; run 17: **Gemini "Unavailable" on all 5 models** (Google outage, not quota) → not counted, batch stopped |
| 15 | `kubectl -n shop get deploy -o 'custom-columns=…'`; `bench run … --max-runs 10` | Resume | runs 17–24; stopped by hand in a spacing gap at 45 % battery (no fault active) |

**Days 3–5 (2026-11-22 → 24): batch 3, through four interruptions.**

| # | Command | What it did | Result |
|---|---|---|---|
| 16 | `docker info` → down; `orb start` (user's OK) | OrbStack had stopped | cluster back in ~60 s; other projects' containers stayed stopped |
| 17 | `kubectl -n shop rollout history deploy/cart` | New ReplicaSets since last time? | Only the bench's own decoys (same-image restarts) |
| 18 | `git worktree prune`; `git worktree add --detach …/wt-bench HEAD`; `ln -s …/.env`; `uv sync` | The scratchpad worktree had been wiped | clean worktree at 1345434 |
| 19 | `bench run … --max-runs 12` 17:49 | | run 25 (no fault) answered "network partition, CoreDNS?": the cluster had restarted **4 min earlier**, and its probe failures were in the agent's look-back window. Graded ❌ (rules don't change mid-exam), flagged |
| 20 | — | The Mac restarted overnight | run 29 cut off (not counted); OrbStack down again, scratchpad wiped again |
| 21 | `orb start`; `pmset -g ps` → "No adapter attached"; wait 15 min of quiet; `bench run … --max-runs 8` | | runs 29–31; calm gate waited ~45 min while **ffmpeg** (another project) held load 15 |
| 22 | `pmset -g log \| grep -E 'Sleep\|Wake'` | Why did run 32 fail? | **Lid closed → the Mac slept mid-run**; on wake the port-forward wasn't ready → "not run" (`caffeinate -i` doesn't stop lid sleep) |
| 23 | — | run 33 | **HTTP 401 "API key not valid"**: the key (unchanged since 11-17) had been revoked → infrastructure failure, not counted, batch stopped |
| 24 | User put a new key in `.env`; checked with a models-list call (no generation quota, key never printed) | | accepted; 50 models visible |
| 25 | `caffeinate -dis … bench run … --max-runs 5` | Last 5 | runs 32–36 all ✅ (the lid was closed again in a spacing gap; run 34 started 4 min after wake) |

**Report (2026-11-24).**

| # | Command | What it did | Result |
|---|---|---|---|
| 26 | `bench report …` (first version) | Correlator over 11-19 → 11-24 in one pass | would read 5 days, but **Prometheus/Loki/Tempo keep 48 h**: runs 1–24 had no telemetry left |
| 27 | `curl …/api/v1/query --data-urlencode 'query=count(up)' --data-urlencode time=…` | Probe old times | data back to 11-22 (gaps = Mac asleep/OrbStack stopped) |
| 28 | Per-run windows inside the kept telemetry; `uv run pytest -q` | Fix | 50 passed |
| 29 | `bench report …` | | 10 runs "measured", but: one window crashed (Isolation Forest had no training data after the Mac slept) and counted as a miss; MTTD 0.0 s; MTTR over 8 "done" actions |
| 30 | `python -m pagerless.correlator run --from … --to …` (run 26's window) | Why 0.0 s? | first alert in the 18:07:30 log bucket (injection 18:08:10): a **spike of successful requests**, then redis as top suspect |
| 31 | Failed window → not measured; MTTR only after a right diagnosis; MTTD shown with its resolution; tests → **52 passed**; `bench report …` | Final report | below |
| 32 | `./scripts/check-secrets.sh`; commit; merge | | exit 0 |

## 👀 What we observed, and what it means
**The headline** ([full report](../bench/bench-20261119-0907-s7/README.md)):

| | Pagerless agent | Blame last rollout | Always most common |
|---|---|---|---|
| failures (24) | **58 %** (39–76) | 25 % (12–45) | 25 % (12–45) |
| red herrings (6) | **67 %** (30–90) | **0 %** (0–39) | 50 % (19–81) |
| negatives (6) | 50 % (19–81) | 50 % (19–81) | 0 % (0–39) |
| **all (36)** | **21/36 = 58 %** (42–73) | 9/36 = 25 % (14–41) | 9/36 = 25 % (14–41) |

![accuracy](../bench/bench-20261119-0907-s7/accuracy.png)

- **The agent beats both baselines, and the intervals don't overlap** (42–73 % vs 14–41 %). That's the one claim 36 runs can support.
- **Red herrings work as designed.** "Blame the last rollout" fell for every decoy (0/6); the agent ignored the innocent change 4 times out of 6.
- **Where the agent is good:** bad releases 6/6, cart↔redis partitions 6/6 (incl. decoys), catalog↔mongo 2/3.
- **Where it's weak, consistently:** it finds the right *service* but confuses *kinds of slowness*: delay-cart → "partition" 3/3; delay-catalog → "CPU" 4 times out of 6. That's a pattern, not noise → the first 9.3 experiment.
- **Detection** (9 runs still inside the kept telemetry): the correlator's top suspect is right 7/9, top-3 8/9; MTTD under one detector slot (30–60 s). The log-pattern detector also flags bursts of *successful* requests (more shoppers ≠ a fault): an open issue.
- **Repair: the honest number is small.** 8 automatic actions completed, but **7 followed a wrong diagnosis** (a CPU guess → scale +1, which fixes no network delay). The guard allowed them because scale-up is low-risk, so no harm was done, but only **1** was a real fix (CPU on gateway → scale, MTTR 198 s). Bad releases were diagnosed 6/6 but their rollbacks waited for approval (re-used ReplicaSets look like rollbacks) → "pending", not repaired. 22 escalations went to a human, as designed for network faults.
- **Same code, very different batches:** 5/14 → 7/10 → 9/12. Batch 1 ran on an overloaded Mac, with the scale-up drift before the reset existed. The prompt and code never changed (`f281f78cffa2`, commit 1345434, clean). This is why the intervals matter, and why conditions belong in the report.

> **Commit ids (2026-11-29):** history was rewritten so every commit is authored by Tirth Chaudhari (Dr-Tee-01). Commit ids in this repo changed; results stored in `sre_bench` keep the ids they were run with: `1409c1740afd` = today's `1345434` (v1 bench), `eb6938198c81` = `170ee13` (v2 bench, journal 036).

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Agent never started in the worktree | No `.env` there (git-ignored) | Symlink it; infra failures fail fast, not counted |
| Runs after a scale-up started from a bigger shop | The playbook's scale +1 stayed | Reset to the baseline size after every run |
| Probes timing out, Prometheus down, mongo-0 not ready | Mac overloaded by another project | Calm gate: load < 8 and Prometheus ready before each run |
| `Authentication failed` on the answer key | Another project's Mongo on `0.0.0.0:27018` won the port | Port 27028; refuse a busy port |
| All Gemini models "Unavailable" | Google outage | Not counted; rerun later |
| OrbStack down, worktree gone | Mac restarted; the scratchpad is wiped on restart | `orb start`, `git worktree prune`, recreate the worktree |
| Run 25 blamed the network on a no-fault run | Cluster restart 4 min before, inside the agent's look-back | Wait ~15 min of quiet after a restart (open: make it a gate) |
| Run 32 "not run" | Lid closed → sleep mid-run → port-forward not ready on wake | Keep the lid open; `caffeinate` can't stop lid sleep |
| HTTP 401 "API key not valid" | Key revoked on Google's side | New key in `.env` by the user; verified with a models-list call |
| Report: 24 runs without telemetry | 48 h retention < a 5-day bench | Correlate per run; older runs "not measured"; next time correlate after each batch |
| One correlator window counted as a miss | Isolation Forest had no training data (Mac asleep the 8 h before) | Failed window = not measured |
| MTTR 183 s over 8 "fixes" | 7 actions followed wrong diagnoses | MTTR only after a right diagnosis; count the wrong-diagnosis actions |

## 🤔 Decisions made
- [ADR-0037](../decisions/0037-sre-bench-scoring.md): 36 seeded runs, baselines, Wilson intervals, correlator per run inside the kept telemetry, MTTR only after a right diagnosis.
- Run 25 kept as graded (❌) and run 28's debatable answer key unchanged: the exam's rules don't change while it's being sat; both are flagged here.

## ✅ Check your understanding
1. The agent scored 58 % and "blame the last rollout" 25 %. Why is that difference believable with only 36 runs, when 5/14 vs 7/10 between batches is not?
2. Pagerless "completed 8 remediations". Why does the report say it fixed 1?
3. Why are 21 fault runs "not measured" for MTTD instead of "missed", and what would you change to measure all of them next time?

<details><summary>Answers</summary>

1. The 95 % intervals don't overlap (42–73 % vs 14–41 %). Batch-sized samples (14 and 10 runs) have intervals so wide (~ ±25 points) that the difference is within noise, and conditions differed (an overloaded Mac in batch 1).
2. 7 of the actions followed a wrong diagnosis (e.g. a network delay diagnosed as CPU → scale +1). They completed and harmed nothing, but fixed nothing. Counting them as fixes would make MTTR look great for the wrong reason.
3. Their metrics and logs were deleted (48 h retention) before the report ran, so there's no evidence either way. Counting them as misses would punish the detectors for a storage setting. Next time: run the correlator at the end of each batch, while the telemetry exists.
</details>

## 💼 Interview talking points
- "On a 36-run benchmark with red herrings and negative tests, my agent got the root cause right 58 % of the time (95 % CI 42–73 %) against 25 % for the 'blame the last deploy' baseline, which fell for every red herring."
- "The most useful finding was the failure pattern: the agent finds the right service but confuses network delay with partitions or CPU. That's my next experiment."
- "I report MTTR only for actions that followed a correct diagnosis. Seven of eight automatic actions followed a wrong one: harmless scale-ups allowed by my guardrails, but not fixes. Counting them would have made the number look good and mean nothing."
- "Telemetry retention was shorter than the benchmark, so detection is reported on the 9 runs I could still measure, never as misses."

## ❓ Open questions / revisit later
- A "quiet since the last cluster restart" gate (runs 25, 34).
- Correlate at the end of every batch (retention 48 h).
- Log-pattern detector: bursts of INFO/2xx lines are not anomalies.
- partition-cart-catalog's answer key (`cart`) is debatable: the cut is both ways.
- Scale-up after a wrong CPU diagnosis: should the playbook check CPU throttling before scaling?

## ⏭ Next step
9.3 — Iterate: an ablation study. First experiment: help the agent tell latency from partition from CPU (a general rule about what each looks like in metrics/traces, never scenario hints), re-run the weak scenarios, compare with intervals.
