# 014 — The scenario runner: failures with an answer key

**Date:** 2026-11-17 · **Roadmap step:** 3.2 · **Branch:** `step/3.2-scenario-runner` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 3: break things on purpose
   ✅ 3.1 Chaos Mesh: inject failures by hand
   ✅ 3.2 scenario runner: inject + record the ground truth (answer key)   ← this entry
      3.3 bad deploys
```

## 🎯 Goal
A script that waits for a healthy shop, injects a failure at an unpredictable moment, **records exactly what was broken, where and when** in MongoDB, observes, cleans up, waits for recovery, measures the impact and cools down. Done when: every injected fault has a ground-truth record.

## 🧠 Concepts learned
- **Ground truth, steady-state gating, jitter, record-before-inject, guaranteed cleanup, cool-down, fixed answer vocabulary, keeping the key secret** → [concepts/16-ground-truth-and-scenarios.md](../concepts/16-ground-truth-and-scenarios.md)
- **Measurement windows bias results:** a 1-minute `rate()` in the recovery check inflated time-to-recover by ~40 s
- **Don't leak the answer through names**

## 🛠 What we built
| File | What it does |
|---|---|
| `chaos/runner/runner/scenarios.py` | 7 scenarios, each with its correct answer (`fault_type`, `root_cause_service`, `root_cause_component`), expected symptoms, Chaos Mesh spec, fault/observe durations; **opaque** object names `sb-<run id>` |
| `chaos/runner/runner/k8s.py` | `kubectl` helpers: apply (incl. server dry run), get, delete, list chaos objects, read a Secret, port-forward context manager |
| `chaos/runner/runner/prom.py` | Steady state (30 s windows) and impact (requests, 5xx by status, peak p95 per service, dependency errors, upstream failures, peak CPU throttling, peak unready pods) |
| `chaos/runner/runner/store.py` | `sre_bench.ground_truth` via a port-forward to `mongo-0` on local 27018; credentials from the Secret; indexes on `run_id` (unique) and injection time |
| `chaos/runner/runner/run.py` | The lifecycle: gate → jitter → record → inject → confirm targets → observe → remove (`finally`) → recover → impact → cool-down |
| `chaos/runner/runner/__main__.py` | CLI: `list`, `validate`, `run [name\|--random --count N]`, `history`, `cleanup` |
| `chaos/runner/tests/test_scenarios.py` | 16 tests: catalogue rules, names opaque and unique, **server dry-run of all 7 manifests**, steady-state rules |
| `chaos/runner/README.md` | How to use it |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/3.2-scenario-runner`; `lsof` 27018; `uv init` + `uv add pymongo` + `--dev pytest` | Branch, port, project | 27018 free; pymongo 4.20.0 |
| 2 | `uv run pytest -q` | Tests | **16 passed** |
| 3 | `python -m runner list` | Catalogue | 7 scenarios: 2 × pod_crash, 1 × network_latency, 2 × network_partition, 2 × cpu_saturation |
| 4 | `python -m runner validate` | Server dry-run | all 7 `created (server dry run)` |
| 5 | `prom.steady_state()` | Health now | `{'gateway_rps': 14.89, 'gateway_5xx_per_s': 0.0, 'pods_not_ready': 0, 'ok': True}` |
| 6 | Noticed while writing the lesson: names like `sb-partition-catalog-mongo-…` leak the answer | 🔧 | Names → `sb-<run_id[:16]>`; test asserts no scenario words in names; still 16 passed |
| 7 | `python -m runner run partition-catalog-mongo` | 💥 New scenario | jitter 30 s; injected 13:09:18 into both catalog pods + mongo-0 (partition target); **441 of 1,618 gateway requests failed**; peak p95 catalog **10,000 ms** (top histogram bucket), gateway 4,756, cart 1,961; fault removed 13:10:19; "recovered" **13:11:20 = 61 s later** |
| 8 | `python -m runner run cpu-stress-catalog` | 💥 | gate OK at 3.29 rps (simulated night); injected into `catalog-…-5njg5`; **0 errors of 275**; p95 catalog 24 ms; recovered 91 s |
| 9 | `python -m runner run pod-kill-cart` | 💥 | killed `cart-…-blxgz`; **0 errors of 1,159**; recovered 76 s |
| 10 | `python -m runner history`; `cleanup` | Answer key | 3 `completed` records with targets, timelines, impact; 0 leftovers |
| 11 | Diagnosis of #7's slow "recovery" | | The gate used `rate(…[1m])`, which keeps showing errors up to a minute after they stop, inflating time-to-recover |
| 12 | Steady-state queries → `[30s]` windows; tests; `run partition-catalog-mongo` again | 🔧 Re-test | fault removed 13:22:50, **recovered 13:23:11 (21 s later)**; time-to-recover **81 s** (was 122 s); 158 of 247 failed (night traffic) |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| catalog ↔ mongo partition = the worst scenario so far (27–64% of requests failed) | catalog is on almost every customer path; losing its DB link hurts most |
| The partition's targets include `mongo-0` | Chaos Mesh records both ends of a partition; the answer key keeps the full list |
| Same scenario, different impact at different times of day | Impact depends on traffic: store it with the record |
| 1-minute rate → 61 s recovery lag; 30 s → 21 s | **How you measure changes the result.** MTTR in SRE-Bench depends on this window |
| Pod-kill and CPU stress: 0 errors | Good "should the agent stay quiet?" questions |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| Object names revealed the scenario | Descriptive names | Opaque `sb-<run id>`; plus (Phase 4) agent RBAC without `chaos-mesh.org` |
| Time-to-recover inflated by ~40 s | 1-minute `rate()` in the recovery gate | 30 s windows |

## 🤔 Decisions made
- Python CLI + kubectl, answer key in `sre_bench.ground_truth`, fixed vocabulary, gate/jitter/cool-down, opaque names → [ADR-0016](../decisions/0016-scenario-runner.md)

## ✅ Check your understanding
1. Why does the runner write the record *before* injecting?
2. Why must the runner wait for steady state before every run?
3. How did a measurement window change "time to recover" by 40 s?
4. Name two ways the answer key could leak to the agent, and the defences.

<details><summary>Answers</summary>

1. If anything fails mid-run, the record still exists (status `injecting`/`failed`), so the benchmark never silently loses track of a fault that may have been injected.
2. Otherwise existing problems mix with the injected one: symptoms and impact wouldn't be caused by the recorded fault, and the "correct answer" would be wrong.
3. Recovery was declared when the gateway's 5xx *rate over the last minute* fell below the threshold. Errors stopped quickly, but a 1-minute average keeps counting them for up to 60 s. With a 30 s window the lag is about two scrapes.
4. (a) Chaos object names or specs readable via Kubernetes: opaque names, plus agent RBAC without chaos-mesh.org. (b) The `sre_bench` database: separate credentials the agent never gets.
</details>

## 💼 Interview talking points
- "I built a scenario runner that injects chaos only from a verified steady state, at a jittered time, writes a ground-truth record before injecting, always removes the fault in a `finally`, measures impact from Prometheus and enforces a cool-down."
- "I found my own benchmark was inflating time-to-recover by ~40 s because the recovery check used a 1-minute rate window. Measurement design matters as much as the system under test."
- "The answer key is sealed: opaque Kubernetes names, a separate database, and the agent will get RBAC that excludes Chaos Mesh objects."

## ❓ Open questions / revisit later
- Run the runner in-cluster (a Job/CronJob) for long unattended SRE-Bench sessions (Phase 9).
- A dedicated MongoDB user for the runner (not root); a restricted one for the agent.
- Record the simulated hour / traffic level explicitly with each run.
- Show runs as Grafana annotations.

## ⏭ Next step
**3.3 Bad deploys:** a *new version* of a service that's broken (memory leak, failing requests, bad config), rolled out like a real release, then rolled back. The most common real-world cause of incidents, and the one Pagerless must learn to undo.
