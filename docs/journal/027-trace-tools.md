# 027 — Trace tools: the agent follows one request to where it broke

**Date:** 2026-11-18 · **Roadmap step:** 7.1 · **Branch:** `step/7.1-trace-tools` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier

## 🗺 You are here
```
✅ Phase 6: detection → 🎯 M4
▶ Phase 7: smarter agent
   7.1 traces + service graph tools: separate the cause from downstream symptoms   ← this entry
   7.2 RAG (runbooks, past incidents) · 7.3 live reasoning UI
```
**Analogy:** a relay race lost. The last runner reports "we lost", but the replay (the trace) shows who dropped the baton: the deepest failing span, not the loudest one.

## 🎯 Goal
`get_traces` and `get_service_graph` tools. Done when: the agent separates the cause from downstream symptoms.

## 🧠 Concepts learned
- **Error paths, deepest failing span, self time, service graphs from traces, head sampling, queries that can break the observer** → [concepts/29-traces-for-diagnosis.md](../concepts/29-traces-for-diagnosis.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `pagerless/src/pagerless/tools/traces.py` | `get_traces` (TraceQL search, ≤ 5 traces summarised: error path, deepest failing span, most self time) and `get_service_graph` (~30 sampled traces → edges with calls/errors/latency); attribute whitelist; time-bounded fetches |
| `tools/registry.py` | The two tool specs + execution; the pinned allowed-tools test updated after review |
| `tools/k8s.py` | `rollout.last_change_kind`: NEW IMAGE (a release) vs SAME IMAGE (restart / config change) |
| `agent/prompts.py` | One general rule: when several services look broken, use traces; the deepest failing span / the worst edge points at the origin (prompt `f281f78cffa2`) |
| `k8s/shop/config.yaml` | `OTEL_TRACES_SAMPLER=parentbased_traceidratio`, `OTEL_TRACES_SAMPLER_ARG=0.2` |
| `k8s/observability/tempo-values.yaml` | `querier.max_concurrent_queries: 2`, `queryFrontend.search.concurrent_jobs: 50`, `GOMEMLIMIT=850MiB` |
| `pagerless/tests/test_traces.py` (+2 in `test_tools.py`) | Deepest failing span and path; no `db.statement`; TraceQL + time-bounded fetch; restart ≠ release |
| ADR-0029, concept 29 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | Read `tools/`; `grep metricsGenerator tempo-values.yaml` | Where do traces come from? | No metrics generator: build the graph from traces |
| 2 | `curl …/tempo/api/search?q={…}`; `…/api/traces/<id>` | Response formats | search: `traceID`, `startTimeUnixNano`, `serviceStats`; trace: `batches` → spans with `parentSpanId`, `status`, attributes (Mongo spans carry `db.statement`: whitelist needed) |
| 3 | Write `traces.py`, register tools; `python -m pagerless.tools list` | | 7 tools |
| 4 | `python -m pagerless.tools get_service_graph '{"minutes": 10}'` | First try | `Tempo trace fetch failed: HTTP 502` |
| 5 | Fetch sampled traces one by one; Grafana log | Which trace? | None: Grafana `dial tcp …:3200: connect: connection refused`: **Tempo down** |
| 6 | `kubectl -n observability get pod tempo-0 …`; restarts in 6 h via Prometheus | | **OOMKilled, 15 restarts** (6 in the last 6 h), compacting blocks |
| 7 | `OTEL_TRACES_SAMPLER(_ARG)` in shop-config; `kubectl apply -k k8s/shop`; `rollout restart` 6 Deployments; `printenv` | 1 trace in 5 | `parentbased_traceidratio` / `0.2` in the pods; Tempo ~280 MiB, stable for 2 min |
| 8 | `get_service_graph` again | | ✅ 9+ edges: gateway → cart/catalog, cart → catalog/redis, catalog → mongodb, **payment → notifier (across Kafka)**; `get_traces` → `HTTP 502` |
| 9 | Tempo state | | **OOMKilled again at 16:59:29**, caused by the tool's ~60 unbounded trace-by-id lookups |
| 10 | Fetches bounded to the trace's start −60/+120 s; sample 20 (+10 failing); run both tools with a memory watcher | | tools OK, no restart, but peak **881 MiB** of 1 GiB |
| 11 | Tempo: `max_concurrent_queries 2`, `concurrent_jobs 50`, `GOMEMLIMIT 850MiB`; `helm upgrade tempo` | | new pod, `GOMEMLIMIT=850MiB` |
| 12 | Both tools ×3 with the watcher | | **peak 268 MiB**, 0 restarts |
| 13 | Prompt rule; `tests/test_traces.py`; `uv run pytest -q` | | 1 failed: the pinned tool list (by design) → reviewed, updated → 64 passed |
| 14 | 💥 `runner run delay-catalog --jitter 0 --observe 300` (17:04:11-17:09:12) + agent "gateway p95 latency above 1 s for the last 2 minutes" | **Live 1** | Used `get_service_graph` + 3× `get_traces`: *"for slow gateway requests, the largest share of latency (500-900 ms) occurs in the call to the catalog service"* → **catalog**, not the gateway or cart (which also looked slow). But **`bad_deploy → catalog (release catalog 0.10)`**: my `rollout restart` (step 7) 8 min earlier looked like a release. 11 model calls, 58,731 tokens, 99.8 s |
| 15 | `get_deploy_history catalog` | Why "release"? | `current_image` = `previous_image` = `catalog:0.10`, last change 10 min ago: nothing said it was only a restart |
| 16 | `rollout.last_change_kind`; test; live | Tool fact | "SAME IMAGE: not a new release, pods restarted (kubectl rollout restart at …)"; 65 passed |
| 17 | 💥 `runner run partition-cart-redis --jitter 0 --observe 300` (17:25:38) + agent "gateway 5xx error rate above 5% for the last minute" | **Live 2** | ✅ **`network_partition → cart`, conf 0.95**: *"Gateway 5xx errors consistently trace to cart service requests failing with TimeoutError … when communicating with Redis"*; ruled out *"Catalog and Gateway … only report errors because they depend on the failing cart service"* and *"No new application release: … a routine restart"*. Used get_service_graph + get_traces; 11 model calls, 66,980 tokens, 103 s |
| 18 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

## 👀 What we observed, and what it means
- **Traces localise**: with only metrics the gateway, cart and catalog all looked slow; the trace put the time in the gateway → catalog call. That's the done-when: cause separated from downstream symptoms.
- **An agent's tool can take down the system it observes.** Unbounded trace lookups OOMKilled Tempo. Tools need the same care as production code: bounded queries, small batches, limits on the backend.
- **Sampling is a budget decision**: 1 in 5 keeps Tempo alive on a laptop; incidents still leave plenty of failing traces.
- **I contaminated a test**: restarting the shop 8 minutes before the fault created a "recent change". The agent's reasoning was sound for what it saw; the tool was missing the distinction a human would make (same image = restart). Fixed in the tool, not in the prompt.
- **Live 2 is the done-when in the agent's own words**: the cause (cart's path to Redis) separated from the victims (gateway, catalog), and the restart correctly not called a release. One evidence line was sloppy ("the issue began immediately after the restart 30 minutes ago"), a reminder that evidence should be graded too (SRE-Bench, Phase 9).

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Tempo OOMKilled (16×) | More traces since 5.2 + unbounded lookups from the new tool | 20 % sampling, time-bounded fetches, query limits, GOMEMLIMIT |
| `bad_deploy` instead of latency | A `rollout restart` looked like a release | `last_change_kind` in the deploy history |
| Tool-list test failed | Pinned on purpose | Reviewed the tools, updated the list |

## 🤔 Decisions made
- [ADR-0029](../decisions/0029-trace-tools.md): two summarising trace tools with an attribute whitelist; 20 % parent-based sampling; time-bounded fetches and Tempo query limits; one general prompt rule; restart vs release in the deploy history.

## ✅ Check your understanding
1. Why is the deepest failing span a better origin guess than the root span?
2. Why did a tool that only READS crash Tempo?
3. Why fix the restart confusion in the tool, not with a prompt rule like "ignore restarts"?

<details><summary>Answers</summary>

1. Errors propagate upward: the root fails because something it called failed. The deepest failing span has no failing child: it's where the failure started (as far as the trace can see).
2. Each unbounded trace-by-id lookup made Tempo search every stored block; dozens in a row used more than its 1 GiB. Reading is not free: bound it.
3. "Same image vs new image" is a fact the tool can state reliably; a prompt rule would ask the model to infer it from two fields and could be wrong in other cases (a restart can matter, e.g. config changes). Give the model facts, keep the prompt general.
</details>

## 💼 Interview talking points
- "I gave my agent trace tools that summarise one request's path down to the deepest failing span; it then localised a latency fault to the right service instead of the loudest one."
- "My first trace tool OOMKilled Tempo; I fixed it with time-bounded lookups, query limits, GOMEMLIMIT and 20 % sampling: peak memory went from 881 to 268 MiB."
- "When the agent misread a pod restart as a release, I fixed the tool's facts rather than adding a prompt hint."

## ❓ Open questions / revisit later
- Re-run the 10-run eval with this prompt (`f281f78cffa2`) and the new tools; compare with 7/10.
- Tail-based sampling (keep all failing traces) if 1-in-5 loses rare errors.
- Feed the correlator's incident + suspects into the agent's alert (Phase 7).

## ⏭ Next step
7.2 — RAG: runbooks and past incidents searchable by the agent (embeddings, vector search in MongoDB).
