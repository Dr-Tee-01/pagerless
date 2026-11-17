# 0013 — Logs: stdlib JSON logging, request IDs, Loki (single binary), Alloy

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Metrics show *that* something is wrong; we also need *what exactly happened* to individual requests, searchable across all pods, and tied together across services. It must fit the laptop's memory.

## Options considered
**In the services**
| Option | Pros | Cons |
|---|---|---|
| **stdlib `logging` + a small JSON formatter + contextvar request IDs** | No dependency; full control; same file in every service | ~100 lines to maintain |
| structlog / python-json-logger | Mature, featureful | Extra dependency; hides the mechanics |
| OpenTelemetry logs | Unified with traces | More moving parts; traces come in 2.3 |

**Collection and storage**
| Option | Pros | Cons |
|---|---|---|
| **Loki (SingleBinary, filesystem) + Alloy** | Grafana-native; indexes labels only (cheap); same Grafana as metrics; ~280 MB together | Text search is a scan within the selected streams |
| Promtail | Familiar | **Deprecated** (chart readme) |
| Elasticsearch/OpenSearch + Kibana | Full-text index, powerful | Heavy (GBs of RAM); another UI |
| `kubectl logs` only | Nothing to run | One pod at a time; gone when pods are replaced |

## Decision
- `app/logs.py` (identical in catalog, cart, gateway): one JSON object per line (`ts, level, service, logger, msg, request_id` + extras); a record factory stamps `request_id` from a contextvar; middleware reads/creates `X-Request-ID`, returns it, writes one access line (5xx → ERROR), skips probes; uvicorn's access log disabled, its other loggers routed into JSON; `color_message` dropped.
- cart forwards `X-Request-ID` to catalog (the gateway already did).
- **Messages are constant text; variable details go in fields** (`msg: "catalog unavailable"`, `path`, `error`). Otherwise messages can't be grouped or counted.
- Loki chart **7.6.0**, `deploymentMode: SingleBinary`, filesystem on a 2 Gi PVC, `auth_enabled: false`, retention 48 h, caches/canary/test/gateway/MinIO off.
- Alloy chart **1.16.0** as **one Deployment** reading logs via the Kubernetes API for namespaces `shop` + `loadgen`; labels `namespace, pod, container, app, level` (from JSON). **Never** request/user IDs as labels.
- Grafana gets a Loki datasource (`uid: loki`); the ShopVerse dashboard adds log volume, an error log panel and a request-ID journey panel.

## Consequences
- ✅ One query follows a request across gateway → cart → catalog; "all errors for a service in the last 5 minutes" is one line of LogQL.
- ✅ Errors group by message (`upstream unreachable` ×68), with details still available as fields.
- ⚠️ MongoDB's own logs are chatty (~150 lines/min, mostly connection noise). Filter or lower its verbosity later.
- ⚠️ `logs.py` and `metrics.py` exist in three copies; extract a shared package if they keep growing.
- ⚠️ Loki keeps 48 h on a 2 Gi local disk; recreating the cluster loses log history.
