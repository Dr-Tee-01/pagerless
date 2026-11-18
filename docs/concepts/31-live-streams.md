# 31 — Live streams: Redis pub/sub and Server-Sent Events

## In one sentence
**Pub/sub** delivers each message to whoever is listening *right now* (and keeps nothing), and **Server-Sent Events** (SSE) let a browser keep one HTTP request open while the server writes events into it, so a page can show an investigation step by step as it happens.

## Analogy: a radio commentator
| Live view | Radio |
|---|---|
| The agent publishing events | The commentator speaking |
| Redis channel `pagerless:live` | The radio frequency |
| Subscribers (the UI server) | Radios tuned in |
| Pub/sub keeps nothing | If your radio was off, you missed it |
| The history list (last 300) | The recording you can play when you tune in late |
| SSE | A phone line left open: the station keeps talking, you only listen |

## How it works (pagerless/ui/)
1. `investigate(..., events=callback)` calls the callback at each moment: started, thought, tool_call, tool_result (size, error, preview), report, finished. A failing callback is ignored: the live view can never break a diagnosis (tested).
2. `--live` publishes each event: `RPUSH` to a history list (trimmed to 300), `PUBLISH` to the channel, in one pipeline (local compose Redis db 3).
3. The UI server (FastAPI, 127.0.0.1:8012) answers `GET /events` with `text/event-stream`: it subscribes FIRST, then sends the history, then forwards live messages (subscribing first means nothing falls between the two). A `: keep-alive` comment every 15 s stops idle connections being closed.
4. The page uses `EventSource("/events")`, which reconnects by itself, and renders each event as a card.

### Pub/sub vs Kafka vs a list
| | Redis pub/sub | Redis list | Kafka |
|---|---|---|---|
| Stores messages | No | Yes (until trimmed) | Yes (retention) |
| Late subscriber sees past messages | No | Yes | Yes (by offset) |
| Use here | live fan-out | "the story so far" | business events, telemetry |

### SSE vs WebSockets
SSE: server → browser only, plain HTTP, automatic reconnect, text. WebSockets: both directions, a different protocol. A live log only needs one direction.

## Common mistakes
- Reading history, *then* subscribing (events between the two are lost).
- Letting the live view's failure break the real work.
- Buffering: proxies (nginx) buffer streamed responses unless told not to (`X-Accel-Buffering: no`).
- Exposing a debug stream publicly (ours listens on 127.0.0.1 only: tool results may contain shop data).

## Interview questions
1. Why does the server subscribe before reading the history?
2. When would you choose SSE over WebSockets?
3. What happens to a pub/sub message if nobody is subscribed?

<details><summary>Answers</summary>

1. If it read the history first, any event published between the read and the subscribe would be in neither. Subscribing first means at worst a duplicate (in the history and live), never a gap.
2. When data flows only from server to browser (live logs, dashboards, notifications): it's plain HTTP and reconnects automatically. WebSockets when the browser must also send a stream (chat, games).
3. It's dropped: Redis pub/sub doesn't store messages. That's why we also keep a short history list.
</details>
