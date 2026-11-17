# 010 — Metrics: Prometheus, Grafana, and the ShopVerse dashboard

**Date:** 2026-11-17 · **Roadmap step:** 2.1 · **Branch:** `step/2.1-metrics` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phase 0: tools  ✅ Phase 1: ShopVerse on Kubernetes, with shoppers
👉 Phase 2: observability
     ✅ 2.1 metrics: Prometheus collects, Grafana shows   ← this entry
        2.2 logs · 2.3 traces
```

## 🎯 Goal
Replace the ad-hoc measuring of Phase 1 with a **standard, always-on metrics system**: every service exposes RED metrics, Prometheus scrapes them (plus Kubernetes and container metrics), Grafana shows a ShopVerse dashboard, and Helm installs it all, reproducibly.

## 🧠 Concepts learned
- **Metrics, Prometheus pull model, counters/gauges/histograms, RED & USE, PromQL, cardinality, PodMonitor, kube-state-metrics, cAdvisor, Grafana dashboards as code, Helm** → [concepts/12-metrics-prometheus-grafana.md](../concepts/12-metrics-prometheus-grafana.md)
- **"No data" vs 0:** a dashboard must distinguish "nothing bad happened" from "monitoring is broken"
- **Readiness only steers NEW connections:** keep-alive pools keep sending traffic to not-ready pods (found here, and it solves journal 008's open question)

## 🛠 What we built / changed
| File | What it does |
|---|---|
| `services/{catalog,cart,gateway}/app/metrics.py` (identical) | RED middleware: `http_requests_total{method,route,status}`, `http_request_duration_seconds` (histogram), `http_requests_in_progress`, `dependency_errors_total{dependency,kind}`; route templates only; probes skipped; `/metrics` on `METRICS_PORT` |
| `services/*/app/main.py` | `metrics.install(app)`, `start_server_from_env()`, dependency-error counters in the exception handlers |
| `services/gateway/app/upstreams.py`, `ratelimit.py` | `upstream_requests_total{upstream,outcome}`, `upstream_request_duration_seconds`, `ratelimit_decisions_total{outcome}` |
| `services/*/tests/test_metrics.py` | 8 tests: counts by route template, probes not counted, histogram exported, dependency/upstream/rate-limit counters |
| `compose.yaml`, `k8s/shop/*.yaml` | Images catalog **0.3**, cart **0.2**, gateway **0.2**; `METRICS_PORT=9102` + container port `metrics` |
| `k8s/kind-cluster.yaml` | New port mappings: Grafana `30300 → localhost:8008`, Prometheus `30090 → localhost:8009` |
| `k8s/observability/values.yaml` | kube-prometheus-stack 93.3.1 settings (no Alertmanager, kind control-plane scrapes off, 2 d / 1 GB retention, small limits, NodePorts, Grafana anonymous Viewer, admin from Secret) |
| `k8s/observability/podmonitor.yaml` | Scrape `metrics` port of catalog/cart/gateway pods, copy the `app` label |
| `k8s/observability/dashboards/build_shopverse.py` → `shopverse.json` | ShopVerse dashboard as code: 4 rows, 20 panels |
| `k8s/observability/kustomization.yaml` | PodMonitor + dashboard ConfigMap (`grafana_dashboard: "1"`) |
| `scripts/k8s-secrets.sh` | + `grafana-admin` Secret (random password) in `observability` |
| `scripts/k8s-up.sh` | 6 steps now: + Helm install (pinned), dashboard, PodMonitor; prints all URLs |

## ⌨️ Every command, what it did, what it showed

### Instrument the services
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/2.1-metrics`; `lsof` on 8008/8009 | Branch; check ports | free |
| 2 | `helm repo add prometheus-community …`; `helm search repo … --versions` | Find the chart | **kube-prometheus-stack 93.3.1** (app v0.95.2) |
| 3 | `uv add prometheus-client` ×3 | Dependency | 0.26.0 |
| 4 | `docker compose up -d mongo redis` + `uv run pytest -q` ×3 | Tests (incl. 8 new metrics tests) | catalog **14**, cart **17**, gateway **18** passed |

### Install the monitoring stack
| # | Command | What it did | Result |
|---|---|---|---|
| 5 | `python3 k8s/observability/dashboards/build_shopverse.py`; `kubectl kustomize k8s/observability` | Generate + render | 20 panels, 18 queries; ConfigMap + PodMonitor |
| 6 | `kind delete cluster` + `./scripts/k8s-up.sh` | Rebuild with new ports, new images and the Helm chart | **exit 0 in 480 s** (first-time download of monitoring images); `STATUS: deployed`; dashboard + PodMonitor created |
| 7 | `kubectl -n observability get pods` | What the chart runs | grafana (3/3), operator, kube-state-metrics, node-exporter ×3, prometheus (2/2): all Running |
| 8 | `curl localhost:8009/api/v1/targets` | What Prometheus scrapes | **26 targets, all up**; `shop/shopverse` = **6** (our pods), ~6–10 ms per scrape |
| 9 | `docker stats` on the nodes | Memory | control-plane 1.09 GiB, worker 907 MiB, worker2 756 MiB ≈ **2.75 GB** |

### PromQL on live data (`scratchpad/promq.py` = instant query API)
| # | Query | Result (simulated 1 AM, 6 shoppers) |
|---|---|---|
| 10 | `sum by (pod) (http_requests_total{app="gateway"})` | 38 and 70: raw counters only climb (their size reflects uptime) |
| 11 | `sum by (app) (rate(http_requests_total[1m]))` | gateway 1.55, catalog 1.49, cart 0.58 req/s |
| 12 | `topk(4, sum by (route) (rate(…{app="gateway"}[1m])))` | `/api/products` 0.52, `/api/products/{product_id}` 0.40, `/api/cart` 0.32, `/api/cart/items` 0.27 |
| 13 | error % (5xx / all, 5 m) `… or vector(0)` | 0.000 |
| 14 | `histogram_quantile(0.95, sum by (le, app) (rate(…_bucket[5m]))) * 1000` | gateway **21 ms**, cart 9.5, catalog 8.2: the gateway includes upstream time + Redis check |
| 15 | `kube_pod_container_status_restarts_total{namespace="shop"}` | all 0, except `seed` = **2** (expected retries before Mongo was ready) |
| 16 | `container_memory_working_set_bytes` per pod | apps ~47–52 MiB, mongo 115, redis 8 |
| 17 | `count(http_requests_total)` | **25** series in total: route templates keep cardinality tiny |

### The dashboard
| # | Command | What it did | Result |
|---|---|---|---|
| 18 | Browser → `http://localhost:8008/d/shopverse` | Opened Grafana (anonymous, no login) | Live: 2.7 req/s, p95 22.1 ms, 0 restarts. **But:** "Pods not ready = 1" (red), "Error rate: No data", "Rate limited: No data" |
| 19 | Fixed `build_shopverse.py`: `or vector(0)`; pods = running-and-not-ready + pending; regenerate + `kubectl apply -k k8s/observability` | 🔧 | Both queries now return **0**; ConfigMap updated; Grafana reloads it by itself |

### Breaking it (shoppers running; ~1 min each; measured with PromQL over the last minute)
| # | What | What Prometheus saw |
|---|---|---|
| 20 | 💥A `kubectl scale deploy/catalog --replicas=0` | gateway: **502** 1.91/s, **504** 2.18/s, **503** 0.51/s (from cart); upstream catalog `timeout` 2.36/s, `unreachable` 1.99/s; cart `dependency_errors{catalog, ConnectError}` 0.56/s; `up{app="catalog"}` → **0 targets** |
| 21 | 💥B `kubectl scale statefulset/redis --replicas=0` | rate limiter **`fail_open` 13.0/s**, `allowed` 0; cart `dependency_errors{redis}` **3.13/s**; gateway 503 3.04/s, 502 0.32/s; **cart pods ready = 0**, yet cart still answering (see #24) |
| 22 | 💥C flood: 20 no-pause users from the Mac, 60 s | `limited` **1,814/s** vs `allowed` 218/s; gateway CPU throttled **98–100%** (0.50 / 0.39 cores); catalog throttled **0%** |
| 23 | Browser: dashboard, last 10 minutes | Top row: 1.3K req/s, error 0.00%, p95 26.8 ms, **rate limited 1.2K/s (red)**, pods 0, restarts 0; latency graphs show the ~5 s outage spikes; lower rows show `fail_open`, `limited`, Redis dependency errors and gateway throttling |

### Investigating "traffic to not-ready pods"
| # | Command | What it did | Result |
|---|---|---|---|
| 24 | Redis → 0; wait until both cart pods `Ready=False`; read EndpointSlice; 6 × `curl /api/cart`; count cart log lines | Is a not-ready pod really excluded? | kube-proxy `mode: iptables`; endpoints **`ready=false serving=false`** for both; all 6 requests → **503 from cart**; cart logs show all 6 arrived (4 + 8 lines = access + error line each) |
| 25 | Same state; from inside a gateway pod, 3 × fresh `urllib` connections to `http://cart`; plus 3 × through the gateway | Fresh vs pooled connections | Fresh: **503** (first, during rule propagation), then **`Connection refused`** ×2. Pooled (gateway): **503 ×3**, still reaching the not-ready pods |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| 26/26 targets up, ~7 ms scrapes, 25 request series | Disabling unreachable kind targets avoids permanent noise; route templates keep cardinality low |
| Gateway p95 > cart/catalog p95 | Latency accumulates through layers |
| "Pods not ready" stuck at 1 | A Completed Job pod is never "ready": count Running-not-ready + Pending instead |
| "No data" for error rate | An empty result must be shown as 0, or it looks like broken monitoring |
| Each incident has a distinct metric fingerprint | catalog gone: 502/504 + upstream unreachable/timeout + `up=0`. Redis gone: `fail_open` + Redis dependency errors + cart unready. Flood: `limited` + gateway throttling only. **These fingerprints are what Pagerless will learn to read** |
| **Readiness didn't stop traffic** to not-ready pods on pooled connections; new connections were refused | Kubernetes Service routing (kube-proxy) only affects **new** connections. Keep-alive pools keep using already-open ones. **Solves journal 008's open question** (why catalog's 503, not a 502, during the node drain) |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| Dashboard "Pods not ready = 1" permanently | The finished seed Job pod counted as not ready | Running-and-not-ready + Pending |
| Dashboard "No data" for error rate / 429s | No matching series → empty result | `… or vector(0)` |
| Commit-time leak check printed `❌  leaked` ×3 (blank names), and the commit went through anyway | zsh didn't split `"ns name key"` into words, so the lookups were empty, and `grep -F ""` matches everything. The check also didn't stop the commit | Verified per secret against the commit and **all git history: 0 occurrences** (a false alarm). Replaced by `scripts/check-secrets.sh` (bash; refuses empty values with exit 2; exit 1 on a real leak), tested with a real staged leak |
| (expected, not a bug) A outage produced 504s, not only 502s | Requests already waiting on, or sent through, connections to catalog pods that were shutting down or gone | Recorded. The exact mix depends on connection state; see open questions |

## 🤔 Decisions made
- Own RED middleware + kube-prometheus-stack 93.3.1 + PodMonitor + dashboards as code + anonymous Grafana viewing (local only) → [ADR-0012](../decisions/0012-metrics-stack.md)
- Metrics on port **9102**, never in a Service; probes excluded from RED
- Mac ports: Grafana **8008**, Prometheus **8009**

## ✅ Check your understanding
1. Why is `route="/products/{product_id}"` used as a label instead of the real URL?
2. Why does the gateway's p95 latency come out higher than cart's and catalog's?
3. With Redis down, which three metrics together tell you "Redis is the cause"?
4. Both cart pods were "not ready", yet the gateway kept reaching them. Why, and why were fresh connections refused?

<details><summary>Answers</summary>

1. Every distinct label value creates its own time series. Real URLs contain product IDs, which would mean thousands of series and growing (high cardinality). The template keeps it to one series per route.
2. A gateway request includes everything behind it: the Redis rate-limit check, the network hop, and the upstream's own processing. Latency adds up through the layers.
3. `ratelimit_decisions_total{outcome="fail_open"}` jumping (the gateway can't reach Redis), `dependency_errors_total{app="cart",dependency="redis"}` jumping (cart can't either), and `kube_pod_status_ready` for cart dropping to 0, while catalog stays healthy.
4. kube-proxy only decides where **new** connections go, and not-ready pods are removed from that choice, so fresh connections found no ready endpoint and were refused. The gateway's HTTP client reuses **keep-alive** connections opened while cart was ready; those stay connected to the same pods, so traffic kept arriving.
</details>

## 💼 Interview talking points
- "I instrumented my services with RED metrics using route templates to bound cardinality (25 series in total), scraped via a PodMonitor on a port that isn't exposed by any Service."
- "My Grafana dashboard is generated from Python and shipped as a ConfigMap. Reviewing it live, I caught two classic dashboard bugs: a completed Job counted as an unready pod, and 'No data' where the right answer was 0."
- "Each failure I injected produced a distinct metric fingerprint: 502/504 plus targets down for a missing service; fail-open rate limiting plus Redis dependency errors for Redis; rate-limited requests plus 100% CPU throttling on the gateway alone for a flood."
- "I proved that Kubernetes readiness only steers new connections: with every cart pod NotReady, fresh connections were refused but the gateway's keep-alive pool kept delivering requests. That explained a puzzle from my node-drain experiment."

## ❓ Open questions / revisit later
- **Keep-alive vs readiness:** should the gateway and cart limit connection lifetime (e.g. `keepalive_expiry`, a max connection age) so unready pods stop receiving traffic quickly? Measure the trade-off later; this is also a realistic Pagerless scenario.
- Scaling catalog to 0 produced both 502s and **504s**: confirm exactly which connections timed out (traces in step 2.3 should show it).
- Prometheus uses an emptyDir: history is lost if its pod restarts.
- The gateway is still the CPU bottleneck under a flood (98–100% throttled).

## ⏭ Next step
**2.2 Logs:** structured JSON logs from every service with the request ID in each line, collected by **Loki**, searchable next to the metrics in Grafana.
