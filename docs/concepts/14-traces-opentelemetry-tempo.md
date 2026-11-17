# 14 — Traces: OpenTelemetry, spans, context propagation, Tempo, TraceQL

## In one sentence
A **trace** is the timeline of one request across every service it touches. It's made of **spans** (one per step: an HTTP request handled, a call to another service, a MongoDB query, a Redis command), nested parent → child, each with a start time, a duration and attributes. **OpenTelemetry** creates and sends them, **Tempo** stores them, and Grafana draws them.

## Analogy: a parcel tracking page
| Tracing | Parcel |
|---|---|
| Trace | The whole delivery |
| Trace ID | The tracking number |
| Span | One leg: "picked up", "sorting hub", "customs", "out for delivery" |
| Parent/child spans | "Sorting hub" contains "scanned", "loaded onto truck" |
| Span duration | How long that leg took. "Stuck at customs 2 days" is instantly visible |
| `traceparent` header | The tracking label stuck on the box, so the next carrier logs under the same number |
| Tempo | The courier's tracking database |

## How it works

### Spans and the waterfall
```
gateway  POST /api/cart/items                         ███████████████████████  11 ms   (SERVER)
├─ gateway  EVALSHA (rate limit, Redis)               █                         0.4 ms (CLIENT)
└─ gateway  POST cart                                  ████████████████████     9 ms   (CLIENT)
   └─ cart  POST /carts/{cart_id}/items                 ██████████████████      8 ms   (SERVER)
      ├─ cart  GET catalog                               ████████               3 ms   (CLIENT)
      │  └─ catalog  GET /products/{product_id}           ██████                2 ms   (SERVER)
      │     └─ catalog  find (MongoDB)                     ███                  0.8 ms (CLIENT)
      ├─ cart  EVALSHA (Redis, add-if-in-stock)                   █             0.5 ms (CLIENT)
      └─ cart  HGETALL / TTL (Redis)                               ██           0.7 ms (CLIENT)
```
Span **kinds**: SERVER (handling an incoming request), CLIENT (calling something else), INTERNAL. Each span records attributes (`http.request.method`, `http.response.status_code`, `db.system`, `error.type`…) and a status (OK / ERROR).

### Context propagation: how the trace crosses services
The caller injects a W3C **`traceparent`** header:
```
traceparent: 00-<32-hex trace id>-<16-hex parent span id>-<flags>
             00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
```
The next service extracts it and makes its SERVER span a child of that span. **Flags:** bit 1 = sampled; bit 2 = "random trace id" (newer spec), so `01` or `03`. Our test first assumed `01` and failed on `03`.

### Who creates which spans (our services)
| Spans | Created by |
|---|---|
| Incoming HTTP requests (SERVER) | `opentelemetry-instrumentation-fastapi` |
| MongoDB commands | `opentelemetry-instrumentation-pymongo` (catalog) |
| Redis commands | `opentelemetry-instrumentation-redis` (cart, gateway's rate limiter) |
| Outgoing HTTP calls with **httpx2** | **Our own** `tracing.client_span()`: no instrumentation exists for httpx2, so we create the CLIENT span and inject `traceparent` ourselves |

### Exporting: OTLP → Tempo
Spans are batched in the background (`BatchSpanProcessor`) and sent with **OTLP over HTTP** to `http://tempo…:4318/v1/traces` (`OTEL_EXPORTER_OTLP_ENDPOINT`). Without that variable (tests, local runs) spans are created but not exported.

### Linking the three signals
| From | To | How |
|---|---|---|
| A log line | Its trace | Every line has `trace_id`; Loki's **derived field** turns it into a link to Tempo |
| A trace/span | Its logs | Tempo's **traces-to-logs**: searches Loki for the trace id in the span's app |
| A metric spike | Example traces | (Exemplars: possible later) |
Metrics notice → logs explain → traces locate.

### Sampling
Recording every request costs storage. Production systems often keep 1–10% (head sampling) or keep all errors and slow traces (tail sampling). Our traffic is small, so we keep **100%** (OpenTelemetry's default `parentbased_always_on`).

### TraceQL (Tempo's query language)
| Query | Meaning |
|---|---|
| `{resource.service.name = "catalog"}` | Traces touching catalog |
| `{status = error}` | Traces with a failed span |
| `{duration > 100ms}` | Slow spans |
| `{span.db.system = "mongodb" && duration > 10ms}` | Slow MongoDB calls |
| `{span.error.type = "ConnectTimeout"}` | Calls that couldn't even connect |

## How Pagerless uses it
- The agent's `get_traces(service, status=error)` tool (Phase 7) finds **where** a slow or failing request spent its time: "p95 jumped, and the time is inside catalog's MongoDB `find`" versus "inside cart waiting for catalog".
- It tells **cause from symptom**: the gateway's 504 span contains cart's span, which contains catalog's failing span. The deepest failing span is the likely root cause.
- `error.type` on CLIENT spans distinguishes *couldn't connect* from *connected but no answer*.

## Common mistakes
- **Not propagating context** on outgoing calls (here: httpx2 needed manual injection), which gives disconnected traces.
- **High-cardinality span names** (`GET /products/6afc…`): use route templates (FastAPI does) and put IDs in attributes.
- **Tracing health checks** (noise): we exclude `/health`, `/ready`, `/metrics`.
- **Exporting synchronously** (adds latency to every request): use a batch processor.
- **Recording secrets in span attributes** (headers, bodies).
- **Assuming fixed trace flags** (`01`): parse the header.

## Interview questions
1. What's the difference between a trace and a span?
2. How does a trace continue from one service into another?
3. Metrics, logs, traces: what is each best for?
4. Why might you sample traces, and what's the trade-off between head and tail sampling?
5. A request is slow. How does a trace show *where*?
6. Your HTTP client library has no OpenTelemetry instrumentation. What do you do?

<details><summary>Answers</summary>

1. A trace is the whole journey of one request (one trace id). A span is one timed operation within it (with its own span id and a parent), such as handling a request, calling a service or running a query.
2. Context propagation: the caller injects the trace context (W3C `traceparent`: trace id + parent span id + flags) into the outgoing request headers. The callee extracts it and parents its spans to it.
3. Metrics: cheap aggregates for detection and trends ("errors are up"). Logs: detailed event records for explanation ("Redis refused the connection"). Traces: per-request timing across services for locating the problem ("the time is spent in catalog's DB call").
4. To cut cost and storage. **Head** sampling decides at the start: cheap and simple, but it may drop the rare interesting (slow or failed) request. **Tail** sampling decides after seeing the whole trace: keeps all errors and slow traces, but needs a collector that buffers traces, which is more complex and uses more memory.
5. The waterfall shows each span's duration nested in its parent. The long bar with little time accounted for by its children is where the time went: a slow DB call, a slow downstream service, or waiting (e.g. retries).
6. Create the CLIENT span manually around the call, inject the propagation headers (`opentelemetry.propagate.inject`), and record the status code and failures on the span. That's what `tracing.client_span()` does for httpx2.
</details>
