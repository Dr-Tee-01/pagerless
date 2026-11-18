# 0031 — Live reasoning UI: an events callback, Redis pub/sub + history list, SSE, one static page

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 7.3: watch the agent's investigation live during a chaos run. The agent runs on the Mac; the eval must not be affected.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Hook | **`investigate(events=callback)`**, no-op by default, failures ignored | Parse the agent's stdout | Structured, testable, zero effect on the eval |
| Transport | **Redis pub/sub `pagerless:live` + history list (300)**, local compose Redis db 3 | Kafka; the UI calls the agent directly | Live fan-out to any number of pages; history for late joiners; Kafka is overkill for a debug view |
| Browser | **SSE (`EventSource`)** | WebSockets; polling | One direction is enough; auto-reconnect; plain HTTP |
| Server | **FastAPI on 127.0.0.1:8012** (`python -m pagerless.ui`) | In the gateway; Grafana panel | Local only (tool results contain shop data); same stack as the services |
| Page | **One static HTML file, no framework**, light/dark | React | Nothing to build |
| Demo without quota | **`python -m pagerless.ui replay <report>`** | — | Re-publishes a saved trail |

## Decision
As above.

## Consequences
- ✅ A page opened mid-investigation shows the story so far, then follows live.
- ⚠️ Replays show tool sizes, not results (the trail doesn't store results).
- ⚠️ Local only by design; a shared dashboard would need auth and redaction.
