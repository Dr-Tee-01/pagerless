# 029 — Live reasoning UI: watch the agent think

**Date:** 2026-11-18 · **Roadmap step:** 7.3 · **Branch:** `step/7.3-live-ui` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier

## 🗺 You are here
```
▶ Phase 7: smarter agent
   ✅ 7.1 trace tools
   ✅ 7.2 RAG
   ✅ 7.3 live reasoning UI   ← this entry (Phase 7 done)
▶ Phase 8: safe remediation (next)
```
**Analogy:** a radio commentary of a match. The agent is the commentator, Redis is the radio frequency, the page is your radio. If you tune in late, a recording (the history list) plays you what you missed, then you're live.

## 🎯 Goal
A page that shows the agent's investigation step by step while it happens. Done when: you can watch it think during a chaos run.

## 🧠 Concepts learned
- **Redis pub/sub vs a list vs Kafka, Server-Sent Events vs WebSockets, subscribe-before-history, keep-alives, buffering** → [concepts/31-live-streams.md](../concepts/31-live-streams.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `agent/investigate.py` | `investigate(..., events=callback)`: one dict per moment (started, thought, tool_call, tool_result, report, finished). `emit()` swallows every exception: the live view can never break a diagnosis |
| `agent/__main__.py` | `--live` plugs in a `Publisher` |
| `ui/live.py` | `Publisher`: `RPUSH` to the history (trimmed to 300) + `PUBLISH` to `pagerless:live`, in one pipeline (local compose Redis db 3) |
| `ui/server.py` | FastAPI on 127.0.0.1:8012: `/` the page, `/events` the SSE stream (subscribe FIRST, then history, then live; `: keep-alive` every 15 s), `/health` |
| `ui/page.html` | One static page, no framework, light/dark; `EventSource("/events")` renders each event as a card |
| `ui/__main__.py` | `python -m pagerless.ui` (server) and `replay <report>` (re-publish a saved trail without using LLM quota) |
| `tests/test_investigate.py` | Events arrive in order, and a callback that raises doesn't change the result |
| `.claude/launch.json` | `pagerless-live`, so the desktop app's browser pane can start and show the page |
| ADR-0031, concept 31 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `uv add fastapi uvicorn` (in `pagerless/`) | The server's libraries | added |
| 2 | Write `ui/`, the `events` hook, the test; `uv run pytest -q` | | 70 passed, 1 skipped |
| 3 | `preview_start pagerless-live` | Start the page in the browser pane | First stuck on "starting": `uv` isn't on the pane's PATH and the first `uv sync` takes a while → absolute `/opt/homebrew/bin/uv`, wait |
| 4 | `curl -s localhost:8012/health` | Server + Redis up? | `{"status":"ok","history":0}` |
| 5 | `uv run python -m pagerless.ui replay reports/20261118T172812Z.json` | A saved investigation, re-published | The page filled card by card; a page opened afterwards showed the whole story at once (history) |
| 6 | `git worktree remove --force …/wt-eval72`; `date -u`; `pmset -g batt`; `kubectl -n shop get pods` | Ready for the live demo after the 7.2 eval | 20:43 UTC, all shop pods Running, 0 chaos objects; **Mac on battery (82 %)** |
| 7 | At 20:57 (≥ 15 min after the eval's last fault): `uv run python -m runner run delay-catalog --observe 300 --jitter 0` (chaos/runner) | The fault | Injected 20:57:07 into both catalog pods; removed 21:02:07; recovered 21:02:08 (301s after injection). Impact: 12 gateway 5xx of 2024 requests; peak p95 {'gateway': 2277.497, 'catalog': 954.605, 'cart': 983.333, 'orders': 242.5}; restarts {}; OOMKilled [] |
| 8 | +45 s: `uv run python -m pagerless.agent --live "gateway p95 latency above 1 s for the last 2 minutes"` | The agent, publishing live | Started 20:57:53, finished 20:58:11 (18.1 s, 10 tool calls, 11 model calls, 60k input tokens, flash-lite). **Answer: `network_latency → catalog` (gateway ↔ catalog), confidence 0.85: correct.** Ruled out: bad deploy (release stable over an hour), CPU saturation (negligible throttling), pod crash |
| 9 | Browser pane on `localhost:8012` (screenshots during the run) | **The done-when test** | **Done-when met.** 8 s after start the page already showed 8 steps (`get_deploy_history` +7.0 s … `search_logs` +10.5 s), status "investigating"; then the green report card and "finished · step limit (10) · 18.1 s · 11 model calls". Two gaps seen: tool previews showed `\u2192` instead of → (ASCII-escaped JSON), and the page didn't show the "ruled out" list. Both fixed (preview with `ensure_ascii=False`, page renders `ruled_out`), server restarted, `replay` of the new report → "Ruled out" ✗ lines visible |
| 10 | `curl -s localhost:8012/health`; `./scripts/check-secrets.sh`; commit; merge | | tests 70 passed, 1 skipped; check-secrets exit 0 |

## 👀 What we observed, and what it means
**You can watch it think.** The page followed the investigation live, one card per tool call, with timings: metrics first (5xx, then the gateway latency histogram), then traces (the first try without a `service` failed, the second worked), the catalog's deploy history, pods, events, logs, CPU throttling, and the service graph. 18 s from alert to report.

**And the diagnosis was right, on the case it got wrong in the 7.2 eval.** In the eval, catalog latency was called `cpu_saturation` once. Here the agent checked catalog's CPU throttling explicitly (step 9), found it negligible, and wrote that into "ruled out". The traces showed the time sitting in the gateway → catalog call while catalog's own work was fast: that's what points at the network. One live run is a demo, not a measurement; the eval (8/10) is the measurement.

**What the live view showed that the terminal didn't:** the full tool results (600-char previews) next to each call. Reading them is how I noticed the escaped arrows, and that the trace tool is called without its required argument (for the second time today: the same mistake as twice in the eval).

**Why the agent stopped at the step limit:** it used all 10 tool calls, then wrote the report from what it had. The report says "step limit (10)", not "model finished": a budget, not a conclusion. It still had enough evidence.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| The preview server stayed "starting" | The app starts the command without my shell's PATH; `uv` wasn't found, and the first sync is slow | Absolute path to `uv` in `.claude/launch.json` |
| The pane showed a browser error page once | It loaded before the server was listening | Navigate again once `/health` answers |
| The docstring said `LPUSH`, the code does `RPUSH` | Written before the code was settled | Comment fixed (RPUSH: newest at the end, the order a page replays it) |

## 🤔 Decisions made
- [ADR-0031](../decisions/0031-live-ui.md): an events callback, Redis pub/sub + a history list, SSE, one static page, local only.

## ✅ Check your understanding
1. Why does the server subscribe to the channel BEFORE it reads the history?
2. What happens to the investigation if Redis is down while `--live` is on?
3. Why SSE and not WebSockets?

<details><summary>Answers</summary>

1. Anything published between reading the history and subscribing would be in neither. Subscribing first means the worst case is a duplicate card, never a gap.
2. Nothing: `emit()` catches every exception from the callback. The page just doesn't update; the diagnosis and report are the same (a test checks it).
3. Data flows one way (agent → browser). SSE is plain HTTP, reconnects by itself and needs no extra protocol.
</details>

## 💼 Interview talking points
- "I built a live view of my AI agent's reasoning: the agent publishes each step to Redis pub/sub, a FastAPI server streams it to the browser with Server-Sent Events, and a history list lets a page opened mid-investigation catch up."
- "The hook is designed so observability can't hurt the thing it observes: every publish error is swallowed, and a test proves a broken callback doesn't change the diagnosis."
- "In the live demo I injected 300 ms of network latency into the catalog service; 45 seconds later the agent was paged, and on the page you can watch it check metrics, traces, the deploy history and CPU throttling, rule out a bad deploy and CPU saturation, and name network latency to catalog in 18 seconds."

## ❓ Open questions / revisit later
- Show tool results in replays (the trail stores only sizes).
- Several investigations at once (one channel per investigation id).
- If it's ever shared beyond this Mac: auth and redaction of shop data.

## ⏭ Next step
8.1 — Remediator: the agent may do exactly four things (rollback, restart, scale, drain), enforced by RBAC and verified.
