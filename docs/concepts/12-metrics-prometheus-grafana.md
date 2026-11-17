# 12 — Metrics: Prometheus, PromQL, Grafana, RED & USE, Helm

## In one sentence
**Metrics** are numbers recorded over time (requests per second, error rate, latency, CPU). **Prometheus** collects them by visiting every service's `/metrics` page every 15 s and stores them as **time series**; **PromQL** queries them; **Grafana** draws them as dashboards; **Helm** installs the whole stack as one package.

## Analogy: a hospital ward
| Metrics world | Hospital |
|---|---|
| `/metrics` page on each pod | The bedside monitor on each patient |
| Prometheus **scrape** every 15 s | A nurse walking the ward, writing every reading in the chart |
| Time series | One line in the chart: "bed 3, heart rate", reading after reading |
| Labels (`app="cart"`, `status="503"`) | Which patient, which measurement |
| PromQL | Questions to the chart: "average heart rate of ward B over the last hour?" |
| Grafana | The graphs on the wall screen |
| RED / USE | The standard checks: for services (Rate, Errors, Duration) and machines (Utilisation, Saturation, Errors) |
| Pagerless (later) | The doctor who reads the charts and decides what's wrong |

## How it works

### The pull model
Each pod serves plain-text metrics on port 9102:
```
http_requests_total{method="GET",route="/products/{product_id}",status="200"} 1742.0
http_request_duration_seconds_bucket{method="GET",route="/categories",le="0.01"} 812.0
```
Prometheus **pulls** (scrapes) them every 15 s, adding target labels (`namespace`, `pod`, `app`). If a target can't be reached, `up{…} = 0`, which is itself a signal.

### Metric types
| Type | Behaviour | Ours |
|---|---|---|
| **Counter** | Only goes up (resets to 0 on restart) | `http_requests_total`, `dependency_errors_total`, `upstream_requests_total`, `ratelimit_decisions_total` |
| **Gauge** | Goes up and down | `http_requests_in_progress`, memory |
| **Histogram** | Counts observations into buckets (`le` = "less than or equal") → percentiles | `http_request_duration_seconds`, `upstream_request_duration_seconds` |

**Never graph a raw counter**: it just climbs. Use `rate()`.

### RED (for services) and USE (for resources)
- **R**ate: `sum by (app) (rate(http_requests_total[1m]))`
- **E**rrors: `sum by (app, status) (rate(http_requests_total{status=~"5.."}[1m]))`
- **D**uration: `histogram_quantile(0.95, sum by (le, app) (rate(http_request_duration_seconds_bucket[1m])))`
- **U**tilisation: CPU used vs limit · **S**aturation: CPU throttling, queueing · **E**rrors: dependency errors, restarts

### PromQL in six moves
| Expression | Meaning |
|---|---|
| `http_requests_total` | Every series with that name (an *instant vector*) |
| `http_requests_total{app="cart",status=~"5.."}` | Filter by labels (`=`, `!=`, `=~` regex, `!~`) |
| `rate(x[1m])` | Per-second increase over the last minute (handles counter resets) |
| `sum by (app) (…)` | Add up, keeping only the `app` label |
| `histogram_quantile(0.95, sum by (le) (rate(x_bucket[1m])))` | p95 from histogram buckets (`le` must be kept) |
| `a / clamp_min(b, 1e-9)` | Ratios (error %) without dividing by zero |

### Cardinality: the classic way to break Prometheus
Every unique combination of label values is its own time series. Using the raw path (`/products/6afc06ab…`) as a label would create **one series per product**, thousands of them, growing forever. We use the **route template** (`/products/{product_id}`). Never put IDs, emails or timestamps in labels.

### Where the other metrics come from
| Source | Gives us | Installed by |
|---|---|---|
| Our services (port 9102) | RED + dependency/upstream/rate-limit counters | our code (`app/metrics.py`) |
| **cAdvisor** (inside the kubelet) | `container_cpu_usage_seconds_total`, `container_cpu_cfs_throttled_periods_total`, `container_memory_working_set_bytes` | Kubernetes itself |
| **kube-state-metrics** | Kubernetes objects as metrics: `kube_pod_status_ready`, `kube_pod_container_status_restarts_total`, deployment replicas | the Helm chart |
| **node-exporter** | Machine CPU, memory, disk, network | the Helm chart |

### How Prometheus finds our pods: PodMonitor
The chart installs the **Prometheus Operator**, which turns small Kubernetes objects into scrape config. Our `PodMonitor` says: "pods labelled `app in (catalog, cart, gateway)`, port named `metrics`, every 15 s, and copy the `app` label". The metrics port is **not in any Service**, so it isn't reachable through the shop's front door.

### Grafana dashboards as code
`k8s/observability/dashboards/build_shopverse.py` generates `shopverse.json`; Kustomize wraps it in a ConfigMap labelled `grafana_dashboard: "1"`; Grafana's sidecar loads it. The dashboard lives in git, gets reviewed like code, and can be regenerated.

### Helm in one minute
- A **chart** is a package of Kubernetes manifests with settings (`values.yaml`).
- `helm upgrade --install <release> <chart> --version X -f values.yaml` installs or upgrades a **release**; `helm list`, `helm rollback`, `helm uninstall`.
- **Pin the version** (`93.3.1`), so a rebuild next month gets the same thing.

## How Pagerless uses it
- Detectors (Phase 6) read these series: error rate, p95, throttling, restarts. Seasonal baselines learn from the daily curve the shoppers create.
- The agent's `query_metrics(promql)` tool (Phase 4) asks exactly these questions.
- `up == 0`, `kube_pod_status_ready`, `dependency_errors_total{dependency="mongo"}`, and gateway `upstream_requests_total{outcome="timeout"}` map directly to diagnoses ("catalog is hung", "Mongo is down").

## Common mistakes
- **Graphing raw counters** instead of `rate()`.
- **High-cardinality labels** (IDs, raw URLs).
- **Averaging percentiles** across pods. Sum the buckets first, then take `histogram_quantile`.
- **Forgetting `le` in `sum by`** for histogram quantiles.
- **Counting health checks as traffic**, which inflates the request rate (we skip `/health`, `/ready`, `/metrics`).
- **Exposing `/metrics` publicly**, which leaks internals. We use a separate port, not in any Service.
- **Unpinned Helm charts.**

## Interview questions
1. Why does Prometheus pull instead of services pushing?
2. Counter vs gauge vs histogram: give an example of each.
3. How do you compute p95 latency across all pods of a service in PromQL?
4. What is cardinality, and how would you accidentally blow it up?
5. What are RED and USE, and when do you use each?
6. Why is `rate(x[1m])` better than looking at `x` for a counter?

<details><summary>Answers</summary>

1. Prometheus controls the timing and knows the full list of targets, so a target that stops answering is detected (`up == 0`). Services don't need to know where monitoring lives. (Short-lived jobs can push via a Pushgateway.)
2. Counter: total requests (only increases). Gauge: requests in progress, memory in use (up and down). Histogram: request durations bucketed, so percentiles can be computed.
3. `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{app="catalog"}[1m])))`: sum the per-pod bucket rates first, keeping `le`, then take the quantile. Never average per-pod p95s.
4. The number of distinct time series = combinations of label values. Putting user IDs, request IDs or raw URLs into labels creates unbounded series, and Prometheus runs out of memory.
5. **RED** (Rate, Errors, Duration) for request-driven services: what users experience. **USE** (Utilisation, Saturation, Errors) for resources (CPU, memory, disks, queues): why it's happening. Use RED to detect, USE to explain.
6. A counter's raw value only grows and resets on restart; its size depends on uptime. `rate()` gives the per-second increase over a window and handles resets, which is what actually changes during an incident.
</details>
