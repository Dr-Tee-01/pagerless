# 0012 — Metrics: our own RED middleware + kube-prometheus-stack + dashboards as code

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Pagerless needs a standard, queryable record of how every service behaves over time (rate, errors, latency, saturation, restarts) instead of the ad-hoc scripts we used in Phase 1. It must stay small enough for a 16 GB laptop.

## Options considered
**Instrumenting the services**
| Option | Pros | Cons |
|---|---|---|
| **Own ~70-line middleware with `prometheus_client`** | Full control of labels (route templates, no IDs); teaches what's measured; no compatibility risk with new FastAPI/Starlette | A file copied into 3 services |
| `prometheus-fastapi-instrumentator` | Less code | Another dependency; groups status codes by default; less visible |
| OpenTelemetry metrics | One SDK for metrics + traces | More moving parts now; traces arrive in step 2.3 |

**The monitoring stack**
| Option | Pros | Cons |
|---|---|---|
| **kube-prometheus-stack (Helm, pinned 93.3.1)** | Industry standard: Prometheus + Operator + Grafana + kube-state-metrics + node-exporter + dashboards in one release | ~1 GB RAM; many components |
| Plain Prometheus + Grafana charts | Lighter | Hand-wiring scrape config and Kubernetes metrics |
| Hosted (Grafana Cloud, Datadog) | Nothing to run | Account, cost, data leaves the laptop |

## Decision
- `app/metrics.py` in catalog, cart, gateway: `http_requests_total{method,route,status}`, `http_request_duration_seconds` histogram, `http_requests_in_progress`, `dependency_errors_total{dependency,kind}`; gateway adds `upstream_requests_total{upstream,outcome}`, `upstream_request_duration_seconds`, `ratelimit_decisions_total{outcome}`. Route **templates** only; probes skipped.
- Metrics served on **port 9102** (`METRICS_PORT`), **not in any Service**; scraped by a **PodMonitor** with `podTargetLabels: [app]`.
- kube-prometheus-stack with: no Alertmanager (Phase 6), unreachable kind control-plane scrapes disabled, 2 d / 1 GB retention, small resource limits, selectors open to all namespaces.
- Grafana: admin password from a generated Secret; **anonymous Viewer** access (local only); NodePort 30300 → `localhost:8008`. Prometheus NodePort 30090 → `localhost:8009`.
- Dashboard **as code**: `build_shopverse.py` → `shopverse.json` → ConfigMap (`grafana_dashboard: "1"`).
- Images bumped: catalog 0.3, cart 0.2, gateway 0.2.

## Consequences
- ✅ All 26 targets up (none permanently down), ~7 ms per scrape, only 25 request series in total.
- ✅ One command (`scripts/k8s-up.sh`) installs shop + monitoring + dashboard + shoppers.
- ⚠️ Prometheus data is on an emptyDir: lost if its pod restarts. Fine for 2 days of local history.
- ⚠️ `metrics.py` exists in three copies; extract a shared package if it grows.
- ⚠️ Anonymous Grafana viewing must never be enabled on a shared or public cluster.
