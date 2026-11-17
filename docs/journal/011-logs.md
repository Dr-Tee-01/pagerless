# 011 — Logs: structured JSON, request IDs, Loki and Alloy

**Date:** 2026-11-17 · **Roadmap step:** 2.2 · **Branch:** `step/2.2-logs` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 2: observability
   ✅ 2.1 metrics: how many, how fast, how many failed
   ✅ 2.2 logs: what exactly happened to THIS request, and why   ← this entry
      2.3 traces: where the time went, hop by hop
```

## 🎯 Goal
Every service writes **structured JSON logs**; one **request ID** links every line a request causes across services; **Alloy** ships all pod logs to **Loki**; we search them with **LogQL** in Grafana, next to the metrics. Done when: *find all errors for one service in the last 5 minutes*.

## 🧠 Concepts learned
- **Structured logs, log levels, request/correlation IDs, Loki labels vs text, Alloy pipeline, LogQL** → [concepts/13-logs-loki.md](../concepts/13-logs-loki.md)
- **Constant messages, details in fields:** otherwise messages can't be grouped (a "cardinality" problem in text)
- **Label vs field in LogQL:** filtering on a field that isn't a label silently matches everything
- **Jobs are immutable**, and **image tags must never be reused**

## 🛠 What we built / changed
| File | What it does |
|---|---|
| `services/{catalog,cart,gateway}/app/logs.py` (identical) | JSON formatter; contextvar `REQUEST_ID` + record factory; `install()` middleware (request id in/out, one access line, 5xx → ERROR, probes skipped); uvicorn routed to JSON, its access log disabled, `color_message` dropped |
| `services/*/app/main.py` | `logs.setup("<service>")` + `logs.install(app)`; error logs rewritten: constant `msg` + `method/path/error` fields; the gateway's old step-1.3 middleware removed |
| `services/gateway/app/ratelimit.py` | Fail-open warning with constant message + `error` field |
| `services/cart/app/catalog_client.py` | Forwards `X-Request-ID` to catalog; optional `transport` for tests |
| `services/*/tests/test_logs.py` | 13 tests: one-line JSON, id echoed + on the access line, id generated, probes not logged; cart: id forwarded to catalog |
| `k8s/observability/loki-values.yaml` | Loki 7.6.0 SingleBinary, filesystem 2 Gi, 48 h retention, no auth, extras off |
| `k8s/observability/alloy-values.yaml` | Alloy 1.16.0, 1 Deployment, `shop` + `loadgen`, labels namespace/pod/container/app/level |
| `k8s/observability/values.yaml` | Grafana: Loki datasource (`uid: loki`) |
| `k8s/observability/dashboards/build_shopverse.py` | Logs row: log volume by app/level, error log panel, request-ID journey panel + `request_id` textbox (24 panels) |
| `scripts/k8s-up.sh` | Installs Loki + Alloy (pinned); deletes the seed Job before apply; `helm repo update` failure is a warning |
| `compose.yaml`, `k8s/shop/*.yaml` | Images: catalog **0.6**, cart **0.5**, gateway **0.5** |

## ⌨️ Every command, what it did, what it showed

### Build
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/2.2-logs`; `helm repo add grafana …`; `helm search repo` loki/alloy/promtail | Branch; find charts | loki **7.6.0** (app 3.6.18), alloy **1.16.0** (v1.22.0); promtail readme: **"This promtail and this chart is deprecated"** |
| 2 | `helm show values grafana/loki --version 7.6.0 \| grep …` | Read the real defaults | `deploymentMode: SimpleScalable` (needs object storage), `storage.type: s3`, `singleBinary.replicas: 0`, `auth_enabled: true` |
| 3 | Wrote `logs.py`, copied ×3 (`cmp` identical); gateway: removed old middleware | Shared structured logging | |
| 4 | Wrote `test_logs.py` ×3; `uv run pytest -q` | Tests (Compose mongo/redis up) | catalog **18**, cart **22**, gateway **22** passed |
| 5 | Bumped images (0.4/0.3/0.3); `./scripts/k8s-up.sh` | Roll out | ❌ **exit 1 in 16 s**: `The Job "seed" is invalid: spec.template: Invalid value…`. A Job's template can't change, and the catalog image changed |
| 6 | Script: `kubectl -n shop delete job seed --ignore-not-found` before apply; rerun | 🔧 | Rollout OK, new seed Job completed, **JSON lines live** (`"logger": "access", "request_id": …, "duration_ms": 7.3`). But ❌ **exit 1 in 129 s**: `Error: failed to update the following repositories: [https://prometheus-community…]` |
| 7 | Made `helm repo update` non-fatal; dropped uvicorn's `color_message` field; bumped images **again** (0.5/0.4/0.4) | 🔧 | Reusing a tag would have been a trap: the script checks images **by name** and would have skipped loading the new code |
| 8 | Wrote Loki/Alloy values, Loki datasource, script step; `helm template` both | Render check | loki: 1 StatefulSet + Services…; alloy: 1 Deployment + RBAC |
| 9 | `./scripts/k8s-up.sh` | Install Loki + Alloy | **exit 0 in 236 s**; `loki-0` 2/2, alloy 2/2, 0 restarts; **no errors in Alloy's log** (it can read pod logs) |
| 10 | Loki label values via Grafana's datasource proxy | What arrived | namespace `[loadgen, shop]`; app `[cart, catalog, gateway, loadgen, mongo, redis, seed]`; level `[INFO]` |

### Searching (LogQL via `scratchpad/logq.py` → Grafana proxy → Loki)
| # | Query | Result |
|---|---|---|
| 11 | `POST /api/cart/items` with `X-Request-ID: trace-demo-1794916157`, then `{namespace="shop"} \|= "trace-demo-1794916157"` | **3 lines**: catalog `GET /products/… → 200 (1.0 ms)` → cart `POST /carts/tracer/items → 201 (8.4 ms)` → gateway `POST /api/cart/items → 201 (10.8 ms)`: innermost finishes first, durations nest |
| 12 | `sum by (app) (count_over_time({namespace="shop"}[5m]))` | gateway 2,983 · catalog 2,407 · cart 931 · **mongo 745** (chatty) · redis 5 · seed 1 |
| 13 | `{app="gateway"} \| json \| duration_ms > 15` | Gateway requests over 15 ms (16–19 ms) |
| 14 | `{namespace="shop", level="ERROR"}` | none (healthy) |
| 15 | Dashboard regenerated (24 panels) + `kubectl apply -k`; `helm upgrade kps …` | `STATUS: deployed`; datasources `Alertmanager, Loki, Prometheus`; Loki proxy HTTP 200 |

### Investigating incidents with logs
| # | What | Result |
|---|---|---|
| 16 | 💥 Redis → 0 for 45 s, then 💥 catalog → 0 for 45 s | |
| 17 | `{app="cart", level="ERROR"}` (**the done-when**) | `redis error on PUT /carts/…: Error -2 connecting to redis:6379. Name or service not known`: a **DNS** failure (a headless Service with no pods has no DNS record), plus the 503 access lines |
| 18 | `sum by (app) (count_over_time({…, level="ERROR"}[5m]))` | cart 524, gateway 750 |
| 19 | `… {level="ERROR", logger!="access"}` | **Wrong**: same totals. `logger` is a JSON field, not a label, so the selector matched everything |
| 20 | `… \| json \| logger != "access" [5m]` | Right: cart 262, gateway 244 real error messages |
| 21 | Gateway errors during the Redis outage | `cart unreachable: ConnectError`: cart pods were NotReady (readiness needs Redis), so new connections were refused (cf. journal 010) |
| 22 | Journey of failed request `018422c20f2649c9` | gateway **WARNING** rate limiter fail-open → cart ERROR redis error (720 ms of retries) → cart 503 → gateway 503 |
| 23 | A cart error line showed `rid=` empty | Raw line checked: `request_id` **present** (`dc4fa38b800045e5`). My display script cut lines at 150 chars: a tool bug, not a logging bug |
| 24 | `sum by (app, msg) (count_over_time(… \| json …))` | **One group per shopper**: messages embedded the path + error (`catalog unavailable on POST /carts/shopper-09bf…/items: ConnectError…`). Gateway messages grouped fine (`catalog timed out` ×106) |
| 25 | Rewrote 7 log calls: constant `msg` + `method/path/error` fields; images 0.6/0.5/0.5; tests; `k8s-up.sh` | 18/22/22 passed; exit 0 in 112 s |
| 26 | 💥 catalog → 0 for 30 s; group by `msg` again | `catalog unavailable` ×17 · `upstream unreachable` ×68 · `upstream timed out` ×36 (+ leftovers from the earlier incident in the window); details still in fields (`path`, `error`, `request_id`) |
| 27 | Browser: dashboard, Request ID box = `8a1c17a2be6247b9` | Error panel shows `upstream timed out` / `→ 504`; journey panel shows the gateway + cart lines for that id, highlighted |
| 28 | Memory | nodes 1.34 + 1.19 + 0.93 GiB ≈ **3.5 GB**; loki 203 MiB, alloy 79 MiB |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| One id → lines from 3 services, inner first, durations nested | Correlation IDs turn scattered logs into one story |
| The exact error text (`Name or service not known`) | Logs explain *how* something failed; metrics only count it |
| A label-style filter on a JSON field matched everything | Know which keys are labels (`app, level, namespace, pod, container`) and parse the rest (`\| json`) |
| Messages with embedded variables → one group per shopper | Constant messages + fields: groupable, countable, and ready for Phase 6 log-pattern detection |
| Mongo writes ~150 lines/min | Noise worth reducing before log-based anomaly detection |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `The Job "seed" is invalid: spec.template` | Job templates are immutable; the image changed | `kubectl delete job seed --ignore-not-found` before apply (seed is idempotent) |
| `failed to update the following repositories` | Temporary network failure to the chart repo | `helm repo update … \|\| echo warning` (versions are pinned and cached) |
| Ugly `color_message` field | uvicorn adds a coloured copy of its message | Treat it as a standard attribute (dropped) |
| Would-be trap: rebuilding under the same tag | The script checks images by name, so new code wouldn't load | New tags for every code change (0.4 → 0.5 → 0.6) |
| `logger!="access"` in the stream selector did nothing | `logger` is a JSON field, not a label | `\| json \| logger != "access"` |
| Error messages couldn't be grouped | Variables inside `msg` | Constant `msg` + fields |
| `rid=` shown empty | My display script truncated lines | Checked the raw line; the field was present |

## 🤔 Decisions made
- stdlib JSON logging + request IDs + Loki SingleBinary + Alloy Deployment + label policy + constant messages → [ADR-0013](../decisions/0013-logging.md)

## ✅ Check your understanding
1. How does a single request ID end up in log lines from three different services?
2. Why is `request_id` searched with `|= "…"` instead of being a Loki label?
3. Why did `{level="ERROR", logger!="access"}` return the same count as `{level="ERROR"}`?
4. Why change `"redis error on PUT /carts/…: …"` into `msg: "redis error"` + `path` + `error` fields?

<details><summary>Answers</summary>

1. The gateway creates (or keeps) `X-Request-ID` and forwards it; each service's middleware stores it in a context variable, a log record factory stamps it on every log record during that request, and cart forwards it on its call to catalog.
2. Labels define Loki's streams and index. A unique value per request would create millions of tiny streams (cardinality explosion). Searching the text inside a narrow label selection is cheap.
3. `logger` isn't a label (Alloy only promotes `level`). A stream selector on a label that doesn't exist (`!=`) matches all streams. Parse first: `| json | logger != "access"`.
4. With variables in the message, every line is unique, so you can't group or count "how many times did *this* error happen?". A constant message makes the error type countable, and the fields keep the details queryable (`| json | path=~"/carts/.*"`). Phase 6's log-template detection needs this too.
</details>

## 💼 Interview talking points
- "Every service emits one-line JSON logs with a request ID carried in a context variable and propagated over HTTP, so a single LogQL query shows a request's path through gateway, cart and catalog, with nested durations."
- "I keep log messages constant and put variables in fields. I found the problem when grouping errors by message gave one group per user; after the change, errors grouped into three meaningful buckets."
- "Loki only indexes a few low-cardinality labels (namespace, app, level); request IDs are searched as text. I ship logs with Grafana Alloy, since Promtail is deprecated."
- "Logs explained what metrics only counted: a 'Redis error' was actually a DNS failure, because a headless Service with zero pods has no DNS record."

## ❓ Open questions / revisit later
- Mongo's chatty logs: lower its verbosity or drop connection noise in Alloy.
- Error logs from the exception handlers don't include the route template (only the raw path); fine for now.
- Logs and metrics are linked by eye; traces (2.3) will link them by trace id, with timing.
- `logs.py` + `metrics.py` in three copies: a shared package later.

## ⏭ Next step
**2.3 Traces:** OpenTelemetry in every service plus **Tempo**. Each request becomes a timeline of spans (gateway → cart → catalog → MongoDB/Redis), showing exactly where the time goes. It should also answer journal 010's open question about where the 504s came from.
