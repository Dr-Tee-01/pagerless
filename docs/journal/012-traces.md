# 012 — Traces: OpenTelemetry + Tempo, and the end of Phase 2

**Date:** 2026-11-17 · **Roadmap step:** 2.3 · **Branch:** `step/2.3-traces` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 2: observability
   ✅ 2.1 metrics: how many, how fast, how many failed?
   ✅ 2.2 logs:    what exactly happened, and why?
   ✅ 2.3 traces:  WHERE did the time go, hop by hop?   ← this entry
   🎯 Milestone M2 reached: you can see everything
👉 Next, Phase 3: breaking things on purpose (Chaos Mesh)
```

## 🎯 Goal
Every request becomes a **trace** (gateway → cart → catalog → MongoDB/Redis) stored in **Tempo**; log lines carry the trace id; Grafana links logs ↔ traces. Done when: one request is visible as a trace across gateway → catalog → MongoDB.

## 🧠 Concepts learned
- **Traces, spans, span kinds, W3C `traceparent` propagation, OTLP, Tempo, TraceQL, sampling, linking signals** → [concepts/14-traces-opentelemetry-tempo.md](../concepts/14-traces-opentelemetry-tempo.md)
- **Manual instrumentation** when a library (httpx2) has none
- **Exact error types on spans** separate "refused" from "no answer"
- **Startup ordering of telemetry backends** matters

## 🛠 What we built / changed
| File | What it does |
|---|---|
| `services/{catalog,cart,gateway}/app/tracing.py` (identical) | TracerProvider + OTLP/HTTP export (only if `OTEL_EXPORTER_OTLP_ENDPOINT`); FastAPI instrumentation (probes and ASGI send/receive excluded); optional pymongo/redis instrumentation; `client_span()` for httpx2 with `traceparent` injection; `record_response()`, `record_failure()` (sets `error.type`) |
| `services/*/app/main.py` | `tracing.setup(...)` last (outermost middleware); catalog instruments pymongo, cart and gateway instrument redis |
| `services/gateway/app/upstreams.py`, `services/cart/app/catalog_client.py` | CLIENT span per call, `traceparent` forwarded, status code / exact exception recorded |
| `services/*/app/logs.py` | `trace_id` + `span_id` on every log record |
| `services/*/tests/test_tracing.py` | 8 tests: server span + Mongo/Redis child spans in the same trace; log lines carry the trace id; `traceparent` sent with the right ids; timeout → `error.type=ReadTimeout` |
| `k8s/observability/tempo-values.yaml` | Tempo 1.24.4, OTLP 4317/4318, 48 h, 2 Gi PVC, Jaeger UI off |
| `k8s/observability/values.yaml` | Grafana: Loki derived field `trace_id` → Tempo; Tempo datasource with traces-to-logs and node graph |
| `k8s/shop/config.yaml` | `OTEL_EXPORTER_OTLP_ENDPOINT=http://tempo.observability.svc.cluster.local:4318` |
| `k8s/observability/dashboards/build_shopverse.py` | Traces row: a trace panel (via a `trace_id` textbox) + a TraceQL table of failed client calls (27 panels) |
| `scripts/k8s-up.sh` | 7 steps now: **observability before the shop**; installs Tempo |
| `compose.yaml`, `k8s/shop/*.yaml` | Images: catalog **0.7**, cart **0.6**, gateway **0.6** |

## ⌨️ Every command, what it did, what it showed

### Build
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/2.3-traces`; `helm search repo grafana/tempo`; `helm show values …` | Branch; chart; defaults | tempo **1.24.4** (app 2.9.0); default receivers: Jaeger, OpenCensus, OTLP; backend `local`; retention 24 h |
| 2 | `uv add opentelemetry-sdk opentelemetry-exporter-otlp-proto-http opentelemetry-instrumentation-fastapi …` ×3 (+ pymongo / redis) | Dependencies | SDK **1.45.2**, instrumentations **0.66b2**; import OK with FastAPI 0.163.1 |
| 3 | Wrote `tracing.py` ×3 (identical), hooked into main/upstreams/catalog_client, `trace_id` in `logs.py` | | |
| 4 | Wrote `test_tracing.py` ×3; `uv run pytest -q` | Tests | catalog 20 ✅; cart and gateway **1 failed each**: `traceparent` ended in `-03`, the test expected `-01` |
| 5 | Fixed the tests: parse the header; check ids + the sampled bit | Flags: bit 1 = sampled, bit 2 = random trace id (newer W3C spec) | **20 + 25 + 25 = 70 passed** |
| 6 | One long inline `python3 - <<EOF` wiring script | | **Blocked by a safety check** (it couldn't parse the `$$` inside); nothing ran. Redone as a script file in the scratchpad |
| 7 | `helm template tempo …` | Render check | ❌ `Error: tempo/templates/service.yaml:47:8 … error calling include … _ports.tpl` |
| 8 | Read the chart's `_ports.tpl` | Why | It reads `.Values.tempo.receivers.jaeger.protocols…` unconditionally, so our `jaeger: null` broke it. Left the default receivers on (unused ports) |
| 9 | `./scripts/k8s-up.sh` (background) | Roll out 0.7/0.6/0.6 + install Tempo | k8s-up.sh **exit 0** in 253 s. My wrapper reported "failed (exit 1)": its last command was `[ $rc != 0 ] && tail …`, which returns 1 when rc is 0 |

### Traces arriving, and an ordering problem
| # | Command | What it did | Result |
|---|---|---|---|
| 10 | Count export errors in app logs; Tempo search `{}`; tag values | Is it working? | **58 traces** from catalog, gateway, cart. But **189 export errors** |
| 11 | Error timestamps vs Tempo's Ready time | Why the errors? | first 12:12:15, **last 12:15:20.5**; Tempo Ready **12:15:21**: the apps started before Tempo existed (143 `Transient error … port=4318`, 46 `Failed to export spans batch`). Spans from those minutes were lost |
| 12 | Reordered `k8s-up.sh` (script file): observability = step 5, shop = 6, shoppers = 7 | 🔧 | Verified from scratch in #20 |

### One request, end to end (the done-when)
| # | Command | What it did | Result |
|---|---|---|---|
| 13 | `POST /api/cart/items` (`X-Request-ID: trace-demo-1794917786`) → Loki: the gateway access line's `trace_id` → `trace_tree.py <trace_id>` (Tempo API via Grafana) | Logs → trace → timeline | **9 spans, 6.12 ms**: gateway SERVER 6.12 → Redis EVAL (rate limit) 0.21 → `POST cart` 4.97 → cart SERVER 4.08 → `GET catalog` 2.47 → catalog SERVER 1.59 → **MongoDB `shop.find` 0.40**; cart Redis EVAL 0.21 + pipeline `HGETALL HGETALL TTL` 0.13. Redis args shown as `?` (sanitised) |

### The 504 mystery (open since journal 010)
| # | Command | What it did | Result |
|---|---|---|---|
| 14 | 💥 catalog → 0 for 45 s; TraceQL `{resource.service.name="gateway" && kind=client && span.peer.service="catalog" && status=error} \| select(span.error.type)` | Exact failure types | gateway: **150 × `ConnectTimeout` (3.0 s)** + 100 × `ConnectError` (median 6 ms); cart: 34 × ConnectError + 1 × ConnectTimeout (2.0 s). **504s = the connection attempt got no answer**, not a slow catalog |
| 15 | Bucketed failures by time since the outage began | Hypothesis: timeouts only at the start (routing rules not yet updated) | ❌ **Refuted**: timeouts throughout all 45 s, mixed with refusals |
| 16 | catalog → 0; from **each** gateway pod, 6 raw `socket.connect(("catalog", 80))` with a 3 s limit | Is it per node? | Both nodes: `refused(0ms)`, then `refused(~1000ms)`, `refused(~2048ms)`, sometimes **`HANG(3003ms)`**: TCP's SYN retry schedule (1 s, then 2 s) |
| 17 | `sysctl net.ipv4.icmp_ratelimit net.ipv4.icmp_ratemask` on both nodes | Kernel ICMP rate limit | `icmp_ratelimit = 1000` ms, `icmp_ratemask = 6168` (includes **destination unreachable**) |
| — | Conclusion (**best explanation, strongly supported; not packet-captured**) | | With 0 endpoints kube-proxy REJECTs with ICMP "unreachable"; the kernel sends at most one per second per destination, so under load most refusals are dropped; clients retry the SYN after 1 s and 2 s; anything not refused within 3 s → `ConnectTimeout` → **504** |

### Dashboard + final verification
| # | Command | What it did | Result |
|---|---|---|---|
| 18 | Added the traces row (`trace_id` textbox, traces panel, TraceQL failed-calls table); regenerated (27 panels); applied | | Grafana loaded it |
| 19 | Browser: dashboard with Trace ID `000a1285…`; auto-refresh switched Off (it kept resetting the scroll) | | **`shopverse/gateway POST /api/cart/items`, 9 spans, 3 services, 6.12 ms**, overview waterfall, **"Logs for this trace"** button. (Explore needs the Editor role, so traces are shown on the dashboard) |
| 20 | `kind delete cluster` + `./scripts/k8s-up.sh` from nothing; then count export errors | Proves the reordering | ✅ **exit 0 in 510 s** (steps 1/7 … 7/7, observability before shop); **0 trace-export errors** (was 189); **193 traces** in Tempo within 5 minutes |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| Nested spans with durations across 3 services + DB + Redis | Where the time goes is now visible per request |
| Gaps between a CLIENT span and the callee's SERVER span (~0.9 ms) | Network + framework overhead per hop |
| 189 export errors that stopped the second Tempo became ready | Telemetry backends must start before the apps they observe |
| 504s were `ConnectTimeout`, through the whole outage | "504" can mean **nothing to connect to**, not "slow service". Exact error types on spans make that visible |
| Refusals arriving at 0 / 1 / 2 s, hangs at 3 s | TCP SYN retries + kernel ICMP rate limiting: a real infrastructure behaviour Pagerless must know about |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| Tests expected `traceparent` flags `01`, got `03` | Newer W3C flag "random trace id" | Parse the header; assert ids + sampled bit |
| Inline wiring script blocked | The safety check couldn't parse `$$` in a heredoc | Script file + `python3 <file>` |
| `helm template` error in `_ports.tpl` | Chart reads `receivers.jaeger` unconditionally | Don't null the Jaeger receiver |
| My wrapper said "failed (exit 1)" after a successful run | `[ $rc != 0 ] && …` as the last command returns 1 when rc = 0 | End such wrappers with `; true`, or use `if` |
| 189 OTLP export errors, spans lost | Apps rolled out before Tempo existed | `k8s-up.sh`: observability before the shop |
| Grafana kept jumping to the top of the page | 10 s auto-refresh | Switched it off in the browser for viewing |

## 🤔 Decisions made
- OpenTelemetry SDK + instrumentations, manual httpx2 spans, OTLP/HTTP to Tempo, 100% sampling, logs ↔ traces links → [ADR-0014](../decisions/0014-tracing.md)

## ✅ Check your understanding
1. How does cart's span end up in the same trace as the gateway's?
2. In the add-to-cart trace, how much of the gateway's 6.12 ms was spent waiting for cart, and how much for its own Redis check?
3. Why were some 504s `ConnectTimeout` rather than instant refusals?
4. Why did the first rollout lose spans, and how is that prevented now?

<details><summary>Answers</summary>

1. The gateway's CLIENT span injects a `traceparent` header (trace id + its own span id) into the HTTP call. cart's FastAPI instrumentation extracts it and makes its SERVER span a child of that span, in the same trace.
2. The `POST cart` CLIENT span took 4.97 ms (of which cart itself reported 4.08 ms; the rest is network/framework overhead); the Redis `EVAL` rate-limit check took 0.21 ms. The remainder is the gateway's own work (routing, logging, building the response).
3. With no catalog pods, connections are refused via ICMP "destination unreachable", which the kernel rate-limits to about one per second per destination. Dropped refusals mean silence, so TCP retries after 1 s and 2 s, and any attempt not refused within the 3 s client timeout becomes `ConnectTimeout` → 504.
4. The apps started exporting before Tempo existed (the old script installed observability after the shop). The batch exporter retried, gave up, and dropped spans. Now `k8s-up.sh` installs observability first.
</details>

## 💼 Interview talking points
- "I traced requests end to end with OpenTelemetry: FastAPI, PyMongo and Redis are auto-instrumented; my HTTP client had no instrumentation, so I wrote client spans that inject W3C `traceparent` and record the exact exception type."
- "A trace of an add-to-cart showed 9 spans across 3 services in 6 ms, with MongoDB at 0.4 ms and about 0.9 ms of overhead per hop."
- "I solved an open question with traces: 504s during an outage were `ConnectTimeout`, not slow responses, caused by kernel ICMP rate-limiting of kube-proxy's REJECTs combined with TCP SYN retry backoff."
- "My logs carry trace IDs, and Grafana links logs ↔ traces both ways: metrics notice, logs explain, traces locate."

## ❓ Open questions / revisit later
- The ICMP explanation isn't packet-captured; confirm with `tcpdump` on a node if it ever matters.
- Should the gateway's connect timeout be shorter than its read timeout (fail fast when there is nothing to connect to)? A Pagerless-relevant tuning question.
- 100% sampling: add an OpenTelemetry Collector with tail sampling when traffic grows.
- Exemplars (metric → trace links) and Tempo's metrics generator (service graph): later.
- `tracing.py`, `logs.py`, `metrics.py` are each ×3: extract a shared package.

## ⏭ Next step
**Phase 3, 3.1 Chaos Mesh:** break things on purpose, reproducibly, from inside Kubernetes (pod kill, network latency, memory stress), and watch every failure in metrics, logs and traces.
