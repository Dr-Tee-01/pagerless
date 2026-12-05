# 036 — Iterate: an ablation study, v1 → v2 → v3, with controls

**Date:** 2026-11-24 → 2026-12-05 · **Roadmap step:** 9.3 · **Branch:** `step/9.3-iterate` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier

## 🗺 You are here
```
▶ Phase 9: SRE-Bench → M6 "proven with numbers"
   ✅ 9.1 scenarios · ✅ 9.2 scoring
   ✅ 9.3 iterate (what helped, by how much)   ← this entry
✅ Phase 10 (M7) was finished in parallel (journals 037–040)
```
**Analogy:** testing a new fertiliser. Same plants, same beds, one change at a time, and you keep an eye on the plants that were already healthy, because a fix for one problem can quietly hurt something else.

## 🎯 Goal
Find what helps the agent and by how much. Done when: a chart shows accuracy across agent versions (v1 → v2 → v3).

## 🧠 Concepts learned
- **Ablation studies: one change, the same exam, controls, intervals** → [concepts/38-ablation.md](../concepts/38-ablation.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `pagerless/src/pagerless/agent/prompts.py` | **v2** (`7873b4cb32ab`): two general rules: slow vs cut path by the share of calls that fail; CPU vs network by usage at the limit + throttling compared with before + where the waiting is in the trace. **v3** (`85b74f3ac2c4`): the slow/cut rule rewritten: count the *successful* calls on the path, never judge by how long failed calls took |
| `chaos/runner/runner/bench.py` | `bench new … <scenarios>` (a subset plan), `versions()` + `compare()` → `docs/bench/<name>/` (table, Wilson intervals, `versions.png`, `per-scenario.png`) |
| `chaos/runner/runner/__main__.py`, `tests/test_bench.py` | CLI for both; a versions test → 53 passed |
| `docs/bench/ablation-v1-v2/`, `docs/bench/ablation-v1-v2-v3/` | The two comparisons |
| ADR-0038, concept 38 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git checkout -b step/9.3-iterate`; read every delay run's evidence from `sre_bench.agent_results` | What exactly goes wrong? | delay on cart → "partition" (the 300 ms delay makes some Redis calls time out; the agent even wrote "*intermittent*"); delay on catalog → "CPU" (it read an always-rising throttling counter as proof); the traces showed the waiting in the caller's own span |
| 2 | Edit the prompt (2 general rules); `pytest -q` (the answer-key leak test passes) | v2 | 109 passed |
| 3 | `bench new` subset + `bench compare`; smoke test on v1 data | Tooling | v1 on the 7 scenarios: 9/21 = 43 % (24–63) |
| 4 | `bench new --per-scenario 3 --seed 11 <7 scenarios>` → `bench-20261124-0622-s11` | v2 plan: 3 delays + CPU gateway (targets), 3 partitions (**controls**) | 21 runs |
| 5 | `bench run … --max-runs 12` (2026-11-24) | | run 1: `bad_deploy` because the previous bench's cleanup rollback, 12 min earlier, looked like a release; delays right; stopped by the user at 3/21 |
| 6 | (2026-11-29) restart; `--max-runs 18` | | **controls failing**: cart↔catalog and cart↔redis cuts called "latency" ("p50 > 1800 ms on the edge": that is the timeout of *failed* calls) |
| 7 | v3 prompt (one change: count successful calls); commit; worktree at v3 | Ready for after v2 | `85b74f3ac2c4` |
| 8 | `finish-benches.sh` (scratchpad): one run at a time, 13-min gaps, store-based "runs left", retries | v2 batch kept stopping | calm gate stopped twice (macOS storage scan, load 11–23); the Mac slept mid-run → a NetworkChaos object left behind (stopped, not injected) → every later run refused for ~10 h → deleted it; script now removes faults older than 15 min |
| 9 | `uv run python -c "httpx.get(…/v1beta/models)"` vs `curl` | Why did the agent hang 600 s, twice? | Python 160 s, curl 0.4 s on a phone hotspot (IPv6 path); on Wi-Fi Python takes 0.2–0.5 s |
| 10 | (2026-12-05, Wi-Fi, charger) `orb start`; worktrees at the exact v2/v3 commits; 15 quiet minutes; finish script | Last 4 v2 runs, then v3 | v2 complete: 14/21. Script bug: no gap between v2's last run and v3's first → stopped 9 s before injection, gap added |
| 11 | `bench new --per-scenario 2 --seed 13 partition-cart-redis partition-catalog-mongo partition-cart-catalog delay-cart` → `bench-20261205-0753-s13`; run | v3 on the scenarios its change affects | Gemini "Unavailable" on every model twice (not counted, retried); **5/8** |
| 12 | `bench compare v1=… v2=… --scenarios <7> --name ablation-v1-v2`; `bench compare v1=… v2=… v3=… --name ablation-v1-v2-v3` | The done-when chart | below |
| 13 | `pytest -q`; `./scripts/check-secrets.sh`; commit; merge; push | | |

## 👀 What we observed, and what it means
**v1 → v2, same 7 scenarios** ([report](../bench/ablation-v1-v2/README.md)):

| | v1 | v2 |
|---|---|---|
| all | 9/21 = 43 % (24–63) | **14/21 = 67 % (45–83)** |
| delays (3 scenarios) | 2/9 | **7/9** |
| CPU on gateway | 1/3 | 2/3 |
| partitions (controls) | 6/9 | 5/9 |

**v1 → v2 → v3, the 4 scenarios v3 ran** ([report](../bench/ablation-v1-v2-v3/README.md)):

![versions](../bench/ablation-v1-v2-v3/versions.png)

| | v1 | v2 | v3 |
|---|---|---|---|
| all | 6/12 = 50 % | 8/12 = 67 % | 5/8 = 62 % |
| clear cuts (cart↔redis, catalog↔mongo) | 5/6 | 5/6 | **4/4** |
| delay on cart | 0/3 | 3/3 | 1/2 |
| cut cart↔catalog (debatable key) | 1/3 | 0/3 | 0/2 |

- **v2 worked where it aimed**: delays went from 2/9 to 7/9 and CPU from 1/3 to 2/3. The intervals still overlap, so the honest claim is "likely better", with the per-scenario detail showing where.
- **The controls earned their place**: without the partition scenarios, v2 would have looked like a clean win. They showed a rule written for delays nudged real cuts toward "latency" (a cut also looks slow: failed calls hang until the timeout).
- **v3 fixed that** on the clear cuts (4/4) but missed one delay; on 8 runs, v2 and v3 can't be told apart. **Shipped: v3** (the more precise rule, same CPU rule; ADR-0038).
- **cart↔catalog stays at 0–1 out of 3 in every version**: the agent blames catalog because both sides of a two-way cut look sick. The answer key (`cart`) is debatable; flagged since journal 035, not changed mid-experiment.
- **Most of the elapsed time was the machine, not the agent**: sleep, overloads, a slow hotspot, two Gemini outages. Every one of those was caught by a gate (calm machine, steady state, infra failures not counted), so none of them corrupted a grade.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| v2's first run answered `bad_deploy` | The previous bench's cleanup rollback (12 min earlier) shows as a new image | Kept (same rule for every version); v4 idea: "a rollback to a known-good image is a fix" |
| v2 called real cuts "latency" | The rule said timeouts alone don't mean a cut, and the agent judged by failed calls' duration | v3: count successful calls |
| Bench stopped: "machine stayed overloaded for 15 min" | macOS storage scan + OrbStack (load 11–23) | Retry loop; close System Settings → Storage |
| Every run refused for ~10 h | The Mac slept mid-run; the NetworkChaos object stayed (stopped, not injected) | Delete it; the script removes faults older than 15 min |
| `port-forward to pod/mongo-0 not ready` | mongo-0 not ready after the wake (probes timing out) | Wait; retries |
| Agent timed out after 600 s, twice | HTTPS from Python to Gemini took ~160 s on a phone hotspot (curl: 0.4 s) | Use Wi-Fi; check with a models-list call before a bench |
| v3 would have started with no gap after v2 | The bench adds its gap *before* each run except a batch's first | Script waits 13 min after the last v2 log line |
| Gemini "Unavailable" on every model | Google outage | Not counted; retried after 13 min |

## 🤔 Decisions made
- [ADR-0038](../decisions/0038-ablation-v2.md): one general change per version, the same scenarios, partitions as controls, v1 numbers reused from the 9.2 bench; v3 small (4 scenarios × 2, user's choice); **v3 ships**.

## ✅ Check your understanding
1. v2 went from 43 % to 67 %. Why isn't that "proven better"?
2. What would you have concluded without the partition scenarios?
3. Why did v2's rule make real cuts look like latency?

<details><summary>Answers</summary>

1. With 21 runs each, the 95 % intervals (24–63 % and 45–83 %) overlap. The direction is consistent with the targeted scenarios, but more runs would be needed to prove it.
2. That v2 was a clean improvement. The controls showed it moved some real cuts to "latency": a fix can relocate errors instead of removing them.
3. A cut path makes calls hang until the client's timeout, so failed calls look slow. v2 said "timeouts alone don't mean a cut", and the agent read the slow failed calls as latency instead of counting the (absent) successful ones.
</details>

## 💼 Interview talking points
- "I ran an ablation on my agent's prompt: two general diagnostic rules lifted accuracy on the targeted scenarios from 43 % to 67 % on the same 21-run exam. Control scenarios caught a side effect, real network partitions being called latency, which a third version fixed."
- "I report the intervals: v2 is likely better, not proven, and v2 vs v3 is indistinguishable at this sample size. I chose v3 for the more precise rule, not for a noisy two-point difference."

## ❓ Open questions / revisit later
- "A rollback to a known-good image is a fix, not a release" (v4).
- The cart↔catalog answer key: grade "either side" or re-define the scenario as a one-way cut.
- Prefer IPv4 in the Gemini client, or set a connect timeout well below the agent timeout.

## ⏭ Next step
All 40 roadmap steps are done (M6 and M7). Optional: a demo video; more runs for tighter intervals.
