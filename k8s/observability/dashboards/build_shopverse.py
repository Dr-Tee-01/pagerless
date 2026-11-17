"""Generate the ShopVerse Grafana dashboard (dashboard as code, step 2.1).

    python3 k8s/observability/dashboards/build_shopverse.py   # writes shopverse.json next to this file

Grafana loads it automatically: k8s/observability/kustomization.yaml turns shopverse.json into a
ConfigMap labelled grafana_dashboard=1, which Grafana's sidecar watches.

Every panel is one or more PromQL queries. Reading guide: concepts/12-metrics-prometheus-grafana.md
"""

import json
from pathlib import Path

DS = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}  # step 2.2
TEMPO = {"type": "tempo", "uid": "tempo"}  # step 2.3
SHOP = 'namespace="shop"'
APPS = 'app=~"gateway|cart|catalog"'


def stat(title, expr, unit, x, w=4, red_above=None, decimals=1, description=""):
    steps = [{"color": "green", "value": None}]
    if red_above is not None:
        steps.append({"color": "red", "value": red_above})
    return {
        "type": "stat", "title": title, "description": description, "datasource": DS,
        "gridPos": {"x": x, "y": 1, "w": w, "h": 4},
        "targets": [{"refId": "A", "expr": expr, "instant": False}],
        "fieldConfig": {"defaults": {"unit": unit, "decimals": decimals,
                                     "thresholds": {"mode": "absolute", "steps": steps}}, "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                    "colorMode": "background", "graphMode": "area", "textMode": "value"},
    }


def ts(title, targets, unit, x, y, w=12, h=8, description="", stack=False):
    return {
        "type": "timeseries", "title": title, "description": description, "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [{"refId": chr(65 + i), "expr": e, "legendFormat": legend} for i, (e, legend) in enumerate(targets)],
        "fieldConfig": {"defaults": {"unit": unit, "custom": {
            "lineWidth": 2, "fillOpacity": 15 if stack else 5,
            "stacking": {"mode": "normal" if stack else "none", "group": "A"}}}, "overrides": []},
        "options": {"legend": {"displayMode": "table", "placement": "right", "calcs": ["lastNotNull", "max"]},
                    "tooltip": {"mode": "multi", "sort": "desc"}},
    }


def logs_panel(title, expr, x, y, w=12, h=10, description=""):
    return {
        "type": "logs", "title": title, "description": description, "datasource": LOKI,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [{"refId": "A", "expr": expr, "queryType": "range"}],
        "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending",
                    "enableLogDetails": True, "dedupStrategy": "none", "prettifyLogMessage": False},
    }


def row(title, y):
    return {"type": "row", "title": title, "collapsed": False, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []}


def quantile(q, by, selector):
    return f"histogram_quantile({q}, sum by (le, {by}) (rate(http_request_duration_seconds_bucket{{{selector}}}[1m]))) * 1000"


panels = [
    row("Shop health at a glance (what customers feel, measured at the gateway)", 0),
    stat("Requests / s", 'sum(rate(http_requests_total{app="gateway"}[1m]))', "reqps", 0,
         description="All customer requests per second through the front door."),
    # `or vector(0)`: with no 5xx at all the query has no series and Grafana would say "No data",
    # which is indistinguishable from "monitoring is broken" (journal 010). Show an honest 0 instead.
    stat("Error rate (5xx)", '(100 * sum(rate(http_requests_total{app="gateway",status=~"5.."}[1m])) '
         '/ clamp_min(sum(rate(http_requests_total{app="gateway"}[1m])), 1e-9)) or vector(0)', "percent", 4, red_above=1, decimals=2,
         description="Share of customer requests that failed with a server error. Red above 1%."),
    stat("p95 latency", quantile(0.95, "app", 'app="gateway"').replace("sum by (le, app)", "sum by (le)"), "ms", 8,
         red_above=250, description="95% of customer requests were faster than this. Red above 250 ms."),
    stat("Rate limited (429/s)", 'sum(rate(http_requests_total{app="gateway",status="429"}[1m])) or vector(0)', "reqps", 12,
         red_above=1, description="Requests turned away by the rate limiter."),
    # Only RUNNING pods that aren't ready, plus PENDING pods. The first version counted the finished
    # seed Job (Completed pods are never "ready") and showed a permanent red 1: a false alarm (journal 010).
    stat("Pods not ready / pending",
         f'(sum(kube_pod_status_ready{{{SHOP},condition="false"}} * on (namespace, pod) group_left() '
         f'kube_pod_status_phase{{{SHOP},phase="Running"}}) or vector(0)) '
         f'+ (sum(kube_pod_status_phase{{{SHOP},phase="Pending"}}) or vector(0))', "none", 16,
         red_above=1, decimals=0, description="Running pods failing readiness + pods stuck Pending (e.g. mongo-0 during a node drain)."),
    stat("Restarts (1 h)", f'sum(increase(kube_pod_container_status_restarts_total{{{SHOP}}}[1h])) or vector(0)', "none", 20,
         red_above=1, decimals=0, description="Container restarts in the shop namespace over the last hour."),

    row("RED per service: Rate, Errors, Duration", 5),
    ts("Rate: requests / s by service", [(f'sum by (app) (rate(http_requests_total{{{APPS}}}[1m]))', "{{app}}")], "reqps", 0, 6),
    ts("Errors: 4xx/5xx per second by service and status",
       [(f'sum by (app, status) (rate(http_requests_total{{{APPS},status=~"[45].."}}[1m]))', "{{app}} {{status}}")], "reqps", 12, 6),
    ts("Duration: p50 / p95 / p99 by service (ms)",
       [(quantile(0.50, "app", APPS), "p50 {{app}}"), (quantile(0.95, "app", APPS), "p95 {{app}}"),
        (quantile(0.99, "app", APPS), "p99 {{app}}")], "ms", 0, 14),
    ts("Duration: gateway p95 by route (ms)", [(quantile(0.95, "route", 'app="gateway"'), "{{route}}")], "ms", 12, 14),

    row("Inside the gateway, and dependencies", 22),
    ts("Gateway → upstream calls by outcome",
       [('sum by (upstream, outcome) (rate(upstream_requests_total{app="gateway"}[1m]))', "{{upstream}} {{outcome}}")],
       "reqps", 0, 23, w=8, description="2xx/4xx/5xx = the upstream answered; timeout = 504; unreachable = 502."),
    ts("Rate limiter decisions", [('sum by (outcome) (rate(ratelimit_decisions_total{app="gateway"}[1m]))', "{{outcome}}")],
       "reqps", 8, 23, w=8, stack=True, description="fail_open = Redis unreachable, traffic let through unlimited."),
    ts("Dependency errors (Mongo / Redis / catalog)",
       [(f'sum by (app, dependency) (rate(dependency_errors_total{{{APPS}}}[1m]))', "{{app}} → {{dependency}}")],
       "reqps", 16, 23, w=8),

    row("Saturation (USE): CPU, throttling, memory per pod", 31),
    ts("CPU used (cores)", [(f'sum by (pod) (rate(container_cpu_usage_seconds_total{{{SHOP},container!="",container!="POD"}}[1m]))',
                             "{{pod}}")], "none", 0, 32, w=8),
    ts("CPU throttled (% of periods)",
       [(f'100 * sum by (pod) (rate(container_cpu_cfs_throttled_periods_total{{{SHOP},container!=""}}[1m])) '
         f'/ clamp_min(sum by (pod) (rate(container_cpu_cfs_periods_total{{{SHOP},container!=""}}[1m])), 1e-9)', "{{pod}}")],
       "percent", 8, 32, w=8, description="High = the pod hit its CPU limit and was paused (step 1.6's bottleneck signal)."),
    ts("Memory working set", [(f'sum by (pod) (container_memory_working_set_bytes{{{SHOP},container!="",container!="POD"}})',
                              "{{pod}}")], "bytes", 16, 32, w=8, description="What counts towards the memory limit (OOMKilled above it)."),

    row("Logs (Loki): what exactly happened", 40),
    {**ts("Log lines per minute by app and level",
          [('sum by (app, level) (count_over_time({namespace="shop", app=~"gateway|cart|catalog"}[1m]))', "{{app}} {{level}}")],
          "none", 0, 41, w=8, stack=True, description="A metric computed from logs: a burst of ERROR lines stands out."),
       "datasource": LOKI},
    logs_panel("Errors in the shop (newest first)", '{namespace="shop", level="ERROR"}', 8, 41, w=16,
               description="Every ERROR line from catalog, cart and gateway. Expand a line to see all its fields."),
    logs_panel("One request's journey: paste a request id in the box at the top",
               '{namespace="shop"} |= "$request_id"', 0, 51, w=24, h=8,
               description="Every line, from every service, that carries this request id (X-Request-ID response header)."),

    row("Traces (Tempo): where the time went", 59),
    {
        "type": "traces", "title": "One request's trace: paste a trace_id (from any log line) in the box at the top",
        "datasource": TEMPO, "gridPos": {"x": 0, "y": 60, "w": 24, "h": 14},
        "targets": [{"refId": "A", "datasource": TEMPO, "queryType": "traceql", "query": "$trace_id"}],
        "description": "Every log line has a trace_id. The waterfall shows each step (gateway, cart, catalog, MongoDB, Redis) and how long it took.",
    },
    {
        "type": "table", "title": "Recent failed calls between services (TraceQL)", "datasource": TEMPO,
        "gridPos": {"x": 0, "y": 74, "w": 24, "h": 8},
        "targets": [{"refId": "A", "datasource": TEMPO, "queryType": "traceql", "limit": 20, "tableType": "spans",
                     "query": "{kind=client && status=error} | select(span.peer.service, span.error.type)"}],
        "description": "Client spans that failed: who called whom, and the exact error (ConnectError = refused, ConnectTimeout = no answer at all).",
    },
]

dashboard = {
    "uid": "shopverse", "title": "ShopVerse", "tags": ["pagerless", "shopverse"],
    "timezone": "browser", "refresh": "10s", "schemaVersion": 39,
    "time": {"from": "now-30m", "to": "now"},
    "panels": panels,
    # A text box at the top of the dashboard; the "journey" panel searches the logs for its value.
    "templating": {"list": [
        {"type": "textbox", "name": "request_id", "label": "Request ID",
         "query": "paste-a-request-id", "current": {"text": "paste-a-request-id", "value": "paste-a-request-id"}},
        {"type": "textbox", "name": "trace_id", "label": "Trace ID",   # step 2.3
         "query": "", "current": {"text": "", "value": ""}},
    ]},
}

out = Path(__file__).with_name("shopverse.json")
out.write_text(json.dumps(dashboard, indent=2) + "\n")
print(f"wrote {out} ({len(panels)} panels)")
