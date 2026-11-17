# 0014 — Traces: OpenTelemetry SDK + instrumentations, manual httpx2 spans, OTLP → Tempo

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Metrics say *that* something is wrong and logs say *what* happened; we still couldn't see *where the time goes* inside one request as it crosses gateway → cart → catalog → MongoDB/Redis, or tell "slow" from "couldn't connect".

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Instrumentation | **OpenTelemetry SDK 1.45.2** + instrumentations 0.66b2 (fastapi, pymongo, redis) | Vendor agents; zero-code auto-instrumentation (`opentelemetry-instrument`) | Vendor-neutral standard; explicit setup in code is easier to understand and test |
| httpx2 calls | **Our own `client_span()`**: CLIENT span + `inject()` of `traceparent` | Switch back to `httpx` (has an instrumentation) | httpx2 has no instrumentation; manual spans also let us record `error.type` (ConnectTimeout vs ReadTimeout) |
| Transport | **OTLP/HTTP directly to Tempo** (`OTEL_EXPORTER_OTLP_ENDPOINT`) | Through Alloy/an OTel Collector | Fewer moving parts now; a collector becomes useful for tail sampling later |
| Backend | **Tempo 1.24.4 (monolithic)**, local storage 2 Gi, 48 h | Jaeger; Zipkin; tempo-distributed | Grafana-native, cheap (object/local storage, no index), TraceQL |
| Sampling | **100%** (parent-based always-on) | 1–10% head sampling; tail sampling | Low traffic locally; we want every incident's traces |
| Linking | Loki derived field `trace_id` → Tempo; Tempo traces-to-logs → Loki (`service.name` → `app`) | None | Jump between the signals in one click |

## Decision
- `app/tracing.py` (identical ×3): `setup(service, app, instrument=(…))` after metrics/logs so tracing is the outermost middleware; probes excluded; ASGI send/receive spans excluded; `client_span()`, `record_response()`, `record_failure()`.
- `logs.py` stamps `trace_id`/`span_id` on every log record.
- Tempo values: OTLP grpc 4317 / http 4318. The Jaeger/OpenCensus receivers are **left on**: chart 1.24.4's service template dereferences `receivers.jaeger` unconditionally (setting it to `null` fails to render).
- `k8s-up.sh` installs **observability before the shop**, so no spans are lost at startup.
- Dashboard: a trace panel driven by a `trace_id` textbox + a TraceQL table of failed client calls.
- Images: catalog 0.7, cart 0.6, gateway 0.6.

## Consequences
- ✅ One request = one trace across 3 services + MongoDB + Redis (9 spans, 6.12 ms).
- ✅ Failure types on spans answered journal 010's open question (504s = `ConnectTimeout`).
- ⚠️ Redis span statements are sanitised (`EVAL ? ? ?`): good for privacy, less detail.
- ⚠️ 100% sampling won't scale to real traffic; revisit with a collector + tail sampling.
- ⚠️ `tracing.py`, `logs.py` and `metrics.py` are each copied ×3: time to consider a shared package.
