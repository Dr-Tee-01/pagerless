# 13 — Logs: structured JSON, request IDs, Loki, Alloy, LogQL

## In one sentence
**Logs** are timestamped records of individual events ("this request failed because Redis refused the connection"). **Structured** logs are JSON objects that machines can filter. A **request ID** in every line ties together everything one request caused across services. **Alloy** collects pod logs, **Loki** stores and indexes them by a few labels, and **LogQL** searches them in Grafana.

## Analogy: the nurses' notes
| Logs world | Hospital |
|---|---|
| Metrics (step 2.1) | The vital-signs chart: numbers at a glance |
| A log line | One nurse's note: "10:42, bed 3, chest pain, gave aspirin" |
| Structured (JSON) log | A note written on a form with fixed boxes (time, ward, patient, event) instead of free handwriting |
| **Request ID** | The patient's **wristband number**, written on every note in every ward they visit |
| Alloy | The porter who collects the notes from every ward |
| Loki | The records office, filed by ward and severity (labels), searchable by text |
| LogQL | "Show me all notes for wristband 8ac1… from any ward, in the last hour" |

## How it works

### Structured logs
Before (step 1.3):
```
INFO gateway: rid=8ac1fd83245a4f5d GET /api/cart -> 200 in 1.9 ms
```
After (step 2.2), one JSON object per line:
```json
{"ts": "2026-11-17T11:43:27.875Z", "level": "INFO", "service": "gateway", "logger": "access",
 "msg": "GET /api/cart -> 200", "request_id": "09be1164118746bc",
 "method": "GET", "path": "/api/cart", "route": "/api/cart", "status": 200, "duration_ms": 7.3}
```
- Fields can be filtered and compared (`status >= 500`, `duration_ms > 100`) without fragile text parsing.
- The same fields in every service, so one query works everywhere.
- Python's `logging` with a JSON formatter, and **extras**: `log.error("…", extra={"upstream": "catalog"})` becomes a field.

### Log levels
| Level | Use for | Ours |
|---|---|---|
| DEBUG | Developer detail | off (`LOG_LEVEL`) |
| INFO | Normal events | access lines < 500, startup |
| WARNING | Unusual but handled | rate limiter fail-open |
| ERROR | A request failed / a dependency is broken | access lines ≥ 500, Redis/Mongo/catalog errors |

### Request IDs (correlation IDs) across services
```
customer ──► gateway (creates or keeps X-Request-ID: abc)
                 ├─► cart  (X-Request-ID: abc) ──► catalog (X-Request-ID: abc)
                 └─ every log line, in every service, carries "request_id": "abc"
```
Implementation: middleware reads the header (or creates an id) → stores it in a **context variable** (per-request, async-safe) → a **log record factory** stamps it on every record → outgoing HTTP calls forward it → the response returns it. One LogQL search, `|= "abc"`, shows the whole journey.

### Collection: Alloy → Loki
- Containers write to **stdout**; Kubernetes keeps those logs on the node.
- **Alloy** (Promtail's successor) finds pods (`discovery.kubernetes`), turns metadata into labels (`discovery.relabel`), reads logs via the Kubernetes API (`loki.source.kubernetes`), lifts `level` out of the JSON (`loki.process`) and pushes to Loki (`loki.write`).
- One Alloy **Deployment**, not a DaemonSet: API-based reading would duplicate logs if every node's copy read every pod.

### Loki's big idea: index labels, not text
Loki indexes only a small set of **labels** (`namespace`, `app`, `pod`, `container`, `level`) and stores the text compressed. Searching *text* means scanning the chunks for the selected label set, which is cheap if the labels narrow it down.
**Same rule as Prometheus:** labels must have few values. `app`, `level`: good. `request_id`, `user_id`, `path`: **never labels**. Search for them in the text (`|=`) or parse them (`| json`).

### LogQL in six moves
| Query | Meaning |
|---|---|
| `{namespace="shop", app="cart"}` | All cart logs (label selector: required) |
| `{namespace="shop", level="ERROR"}` | All errors in the shop |
| `{namespace="shop"} \|= "09be1164118746bc"` | Lines containing this text: one request's journey |
| `{app="gateway"} \| json \| status >= 500` | Parse JSON, filter on a field |
| `{app="gateway"} \| json \| duration_ms > 100 \| line_format "{{.route}} {{.duration_ms}}ms"` | Slow requests, reformatted |
| `sum by (app) (count_over_time({namespace="shop", level="ERROR"}[1m]))` | **Metrics from logs**: errors per minute per app |

## How Pagerless uses it
- The agent's `search_logs(service, pattern, window)` tool (Phase 4) runs LogQL: "errors in cart in the last 5 minutes" → the exact messages (`Connection refused`, `NOAUTH`, `timed out`).
- Request IDs connect a symptom at the gateway to its cause two services deeper.
- Log template mining (Phase 6) works on the `msg` field of structured lines.
- Metrics say **that** something is wrong; logs say **what** happened. The agent uses both.

## Common mistakes
- **Free-text logs.** Hard to filter; every service formats differently.
- **High-cardinality labels in Loki** (request IDs, user IDs): this slows down or breaks Loki.
- **Logging secrets or personal data** (passwords, tokens, full card numbers). Logs get copied everywhere.
- **Not forwarding the request ID** on outgoing calls: the trail stops at the first hop.
- **Logging every health check**: noise drowns the signal.
- **Several log formats from one service** (our uvicorn lines were plain text until redirected into JSON).

## Interview questions
1. What's the difference between metrics and logs, and when do you need each?
2. Why structured (JSON) logs?
3. How do you follow one request across several services?
4. Why shouldn't a request ID be a Loki label?
5. How does Loki keep costs low compared with full-text-indexing systems like Elasticsearch?
6. What must never go into logs?

<details><summary>Answers</summary>

1. Metrics are cheap aggregated numbers over time: detection, dashboards, alerts ("error rate is 5%"). Logs are per-event detail: diagnosis ("this request failed because Redis refused the connection"). Use metrics to notice, logs (and traces) to explain.
2. Machine-parseable fields with consistent names: filter on `status >= 500`, group by `service`, no fragile regexes, the same query across services.
3. Propagate a correlation/request ID: create it at the edge (gateway), pass it on every outgoing call (`X-Request-ID`), and include it in every log line, then search for it. (Distributed tracing, step 2.3, generalises this with timing.)
4. Every distinct label value creates a new stream. Millions of request IDs would mean millions of tiny streams: index bloat and slow queries. Search the text instead (`|= "<id>"`).
5. It indexes only labels, not the full text, and stores compressed chunks (e.g. in object storage). Queries pick streams by label, then scan text: much less indexing work and storage.
6. Secrets (passwords, tokens, API keys), and sensitive personal data (card numbers, government IDs, health data), unless masked.
</details>
