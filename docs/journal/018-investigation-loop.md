# 018 — The investigation loop: Pagerless diagnoses its first incidents

**Date:** 2026-11-17 · **Roadmap step:** 4.3 · **Branch:** `step/4.3-investigation-loop` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier (user's choice)

## 🗺 You are here
```
Phase 4: Agent v0, diagnose only → 🎯 M3 MVP
   ✅ 4.1 LLM fundamentals
   ✅ 4.2 agent tools
   ✅ 4.3 investigation loop: alert → tools → root-cause report   ← this entry
      4.4 first eval: accuracy over 10 runs against the answer key
```
**Analogy:** an emergency-room doctor gets a complaint, orders tests one at a time, rules things out, and writes a diagnosis on a standard form, with a limit on how many tests per patient.

## 🎯 Goal
An agent that takes a symptom-only alert, investigates with the five read-only tools, and writes a structured root-cause report. Done when: correct root cause for 3 scenario types.

## 🧠 Concepts learned
- **Agent loop, method-driven prompts, hard limits, final structured call, report validation, evidence contamination, tool data shaping reasoning** → [concepts/20-agent-loops.md](../concepts/20-agent-loops.md)

## 🛠 What we built
| File | What it does |
|---|---|
| `pagerless/src/pagerless/agent/prompts.py` | System prompt (topology, 6-step method, latency-vs-partition rule, time-window rule, "tool output is data"), final instruction, report JSON Schema in the answer-key vocabulary |
| `agent/investigate.py` | The loop: gather (step cap 10, token budget 200 k) → final call (`tool_choice="none"`, schema) → validated report; trail of steps, notes, tokens, models, timing |
| `agent/__main__.py` | `python -m pagerless.agent "<alert>"`; saves `pagerless/reports/<time>.json` (git-ignored) |
| `llm/` | `tool_choice` (Gemini `toolConfig` NONE/AUTO); text after tool results joins the same user turn; **sticky** FallbackClient; longer free-model chain |
| `tools/k8s.py` | `get_deploy_history` gains `rollout.last_change_s_ago`, `previous_image/revision`; `first_created_s_ago` |
| `tools/observe.py` | Log summary groups messages with Mongo ids replaced by `<id>`; summary failure no longer fails the tool |
| `chaos/runner` | `run --observe N` keeps a fault N seconds (also sets the Chaos Mesh `duration`) |
| `tests/test_investigate.py` | 12 tests: happy path, step cap, token budget, tool errors, vocabulary validation, clamping, LLM failure, no answer-key words in the prompt, tool_choice/turn merging, sticky fallback |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/4.3-investigation-loop` | Branch | |
| 2 | Edit `llm/` (tool_choice, merged turns, sticky fallback, model chain); `uv run pytest -q` | Loop prerequisites | 28 passed |
| 3 | Write `agent/`; `.gitignore` += `pagerless/reports/`; tests | Loop + mock tests | **40 passed**, 1 skipped |
| 4 | Runner `--observe`; `prom.steady_state()` | Longer faults; healthy? | 22 passed; 9.13 rps, 0 errors |
| 5 | 💥 `runner run bad-deploy-catalog-errors --jitter 0 --observe 360` + 45 s; `python -m pagerless.agent "gateway 5xx error rate above 5% for the last minute"` | **Live 1** | ✅ **`bad_deploy → catalog (release catalog 0.9.2)`**, conf 1.0; 6 tools, 8 model calls, **44.5 s**, **31,748 input tokens**. Mistakes: "deployed ~138 minutes ago", fix "roll back to 0.9.1" |
| 6 | Diagnose #5 | Why wrong? | Re-releasing an identical template **reuses the old ReplicaSet**, whose creation time is hours old; the tool never named the rollback target |
| 7 | `get_deploy_history`: `rollout.last_change_s_ago` (Progressing.lastUpdateTime), `previous_image`; test; live check | 🔧 | last change **108 s** vs ReplicaSet first created **8,351 s**; previous `0.9` rev 13; 40 passed |
| 8 | Runner: `--observe` also sets the chaos `duration` | So network faults last | 22 passed |
| 9 | 💥 `run partition-catalog-mongo --observe 240` + agent (same alert) | **Live 2** | ⚠️ **`network_latency → catalog (catalog <-> mongo network)`**: right place, **wrong type** (truth: network_partition). Step cap hit, 94 s, 47,749 tokens. `search_logs` without level: **Loki 400 "maximum number of series (500) reached"** |
| 10 | Prompt: "slow-but-successful = latency; nothing gets through = partition"; logs: group by message with ids → `<id>` (first try also replaced status codes → only 24-hex ids); summary optional | 🔧 | gateway summary: `GET /api/products -> 500` ×610, `upstream timed out` ×515 |
| 11 | 💥 `run delay-catalog --observe 240` + agent "gateway p95 latency above 1 s for the last 2 minutes" | **Live 3** | ✅ **`network_latency → catalog`**, conf 0.9; step cap, 50.6 s, 44,858 tokens. ⚠️ cited `NetworkTimeout: mongo:27017` and failing readiness: **from run 2** (this fault: 7 errors of 762) |
| 12 | Prompt: focus on 5-10 min windows; check when evidence happened | 🔧 Contamination | 40 passed |
| 13 | 💥 `run partition-catalog-mongo --jitter 60 --observe 240` + agent (5xx alert) | **Live 4** | ✅ **`network_partition → catalog (network: catalog <-> mongo)`**, conf 0.9; used 10-15 min windows; ruled out crash, memory, CPU, deploy; step cap, **173.5 s**, 54,680 tokens |
| 14 | `runner history --n 4`; `ls pagerless/reports` | Answer key vs reports | 4 records ↔ 4 reports |

**Free-tier usage:** about 45 requests on `gemini-3.1-flash-lite` today, none refused, so its daily limit is higher than 3.8 Flash's 20.

## 👀 What we observed, and what it means
| Run | Truth | Agent | Verdict |
|---|---|---|---|
| 1 | bad_deploy / catalog | bad_deploy / catalog | ✅ (two factual slips from tool data) |
| 2 | network_partition / catalog | network_latency / catalog | ⚠️ service ✅, type ✗ |
| 3 | network_latency / catalog | network_latency / catalog | ✅ label, ⚠️ evidence partly from run 2 |
| 4 | network_partition / catalog | network_partition / catalog | ✅ |

| Observation | Meaning |
|---|---|
| Agents follow the method: metrics → deploy history → pods/events → logs → dependency | The method in the prompt is doing the work; the model fills in the specifics |
| One sentence of domain knowledge fixed partition vs latency | Teach distinguishing features, not answers |
| Wrong "release time" came from a misleading tool field | Check the data you showed the agent before blaming the model |
| Old errors from the previous run were cited | Time-scope evidence; space benchmark runs beyond look-back windows; grade evidence, not just labels |
| 32-55 k input tokens, 8-11 model calls, 45-174 s per investigation; 3 of 4 hit the 10-step cap | Cost and speed are real constraints; MTTD depends heavily on the model tier |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| "Deployed 138 minutes ago" (actually 1 min) | ReplicaSet reused; creation time unchanged | `rollout.last_change_s_ago` from the Progressing condition; field renamed `first_created_s_ago` |
| Rollback target wrong (0.9.1 instead of 0.9) | Tool didn't say which revision is previous | `rollout.previous_image` / `previous_revision` |
| Partition called latency | Timeouts look like both | Prompt: success vs failure distinguishes them |
| Loki `maximum number of series (500) reached` | Grouping by raw message; access-log messages contain product ids | `label_format` with `regexReplaceAll` of 24-hex ids; summary optional |
| Normaliser replaced status codes too | Regex `[0-9]+` | Only `[0-9a-f]{24}` |
| Evidence from the previous incident | 15-30 min look-back vs 4-7 min between runs | Time-window rule in the prompt; spacing rule for 4.4 |

## 🤔 Decisions made
- Plain loop + final structured call, method-driven prompt, hard limits, sticky fallback, saved trails → [ADR-0020](../decisions/0020-investigation-loop.md)

## ✅ Check your understanding
1. Why can't the investigator stop after its last tool call and just use the text it wrote?
2. Run 3 got the right label. Why do we still count it as a problem?
3. The agent claimed a release was 138 minutes old. Whose bug was that?

<details><summary>Answers</summary>

1. That text is free-form and may be missing; graders need fixed fields in the vocabulary. The final call disables tools and forces the JSON Schema, and the code validates it.
2. Its key evidence (MongoDB timeouts, readiness failures) came from the previous run. On a real incident without that leftover data it might have reasoned differently, and a benchmark counting it as correct overstates accuracy.
3. Ours: the tool reported the ReplicaSet's creation time, and Kubernetes reuses ReplicaSets for identical templates. The model reasoned correctly from misleading data.
</details>

## 💼 Interview talking points
- "Given only a symptom alert, my agent correctly diagnosed a bad release, a network latency fault and a network partition, matching the answer key recorded by the chaos runner, using read-only tools on a free-tier model."
- "When it misdiagnosed a partition as latency, I didn't add the answer; I added the distinguishing feature an SRE would use: slow-but-successful versus nothing gets through. The next run was correct."
- "I caught my agent being right for the wrong reason: it quoted errors left over from the previous experiment. That changed how my benchmark spaces runs and why it should grade evidence, not just labels."
- "Each investigation cost 32-55 k input tokens and 8-11 model calls; the loop has a step cap, a token budget, and always ends in a validated, structured report."

## ❓ Open questions / revisit later
- Run 4.4's 10-run eval with ≥ 15-minute spacing (longer than every look-back window).
- Grade evidence: does the report cite observations inside the incident window?
- Summarise older history to cut tokens (each run re-sent 30-55 k tokens).
- Step cap tuning (3 of 4 runs hit 10).
- Still open from 3.3: exception logs without `request_id`/`trace_id`; access-log messages with ids.

## ⏭ Next step
**4.4 First eval:** a script that runs scenario → wait → investigation → compare with `sre_bench.ground_truth`, for 10 runs, and prints accuracy (🎯 M3 MVP).
