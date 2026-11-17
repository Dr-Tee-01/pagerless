"""Metrics (Prometheus) and logs (Loki) tools for the agent (step 4.2).

Prometheus and Loki have no per-user permissions, so the guard rails are HERE:
  - metrics: queries mentioning "chaos" are refused; result series labelled with a namespace other
    than `shop` are dropped (Prometheus holds the Chaos Mesh pods' own CPU/memory, and the chaos
    daemon getting busy would hint at an injection). Residual risk: an aggregate across ALL
    namespaces still mixes them in (ADR-0019).
  - logs: always scoped to namespace="shop" (Alloy only ships shop + loadgen anyway).
Results are summarised and capped: they are re-sent to the model on every later call.
"""

import json
import os
import re
import time
from typing import Any

import httpx2

PROMETHEUS = os.getenv("PROMETHEUS_URL", "http://localhost:8009")
GRAFANA = os.getenv("GRAFANA_URL", "http://localhost:8008")       # Loki through Grafana's datasource proxy
LOKI = f"{GRAFANA}/api/datasources/proxy/uid/loki/loki/api/v1"
ALLOWED_NAMESPACES = {"shop"}
LOG_SERVICES = ("gateway", "cart", "catalog")
MAX_SERIES, MAX_LINES = 15, 20


class ObserveError(Exception):
    pass


def _http(transport=None) -> httpx2.Client:
    return httpx2.Client(timeout=15.0, transport=transport)


def _num(v: str) -> float | None:
    try:
        f = float(v)
    except ValueError:
        return None
    if f != f or f in (float("inf"), float("-inf")):              # NaN / ±Inf (e.g. 0/0 rates)
        return None
    return round(f, 4)


def _keep(series_labels: dict) -> bool:
    """Drop series from other namespaces, AND any series whose labels mention the chaos tooling:
    `max by (pod) (...)` removes the namespace label, and chaos-daemon pods came through by name."""
    ns = series_labels.get("namespace")
    if ns is not None and ns not in ALLOWED_NAMESPACES:
        return False
    return not any("chaos" in str(v).lower() for v in series_labels.values())


def query_metrics(promql: str, minutes: int = 0, step_s: int = 30, transport=None) -> dict:
    """PromQL. minutes=0: the value now. minutes>0: per series min / max / last over that window."""
    if "chaos" in promql.lower():
        raise ObserveError("queries about the chaos tooling are not allowed")
    minutes = max(0, min(minutes, 180))
    with _http(transport) as http:
        if minutes == 0:
            r = http.get(f"{PROMETHEUS}/api/v1/query", params={"query": promql})
        else:
            end = time.time()
            r = http.get(f"{PROMETHEUS}/api/v1/query_range",
                         params={"query": promql, "start": end - minutes * 60, "end": end, "step": max(step_s, 15)})
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or body.get("status") != "success":
        raise ObserveError(f"Prometheus: {body.get('errorType', r.status_code)}: {body.get('error', r.text)[:300]}")
    result = [s for s in body["data"]["result"] if _keep(s["metric"])]
    series = []
    for s in result:
        labels = {k: v for k, v in s["metric"].items() if k not in ("__name__", "endpoint", "instance", "job", "service",
                                                                     "prometheus", "container_id", "image_id", "uid")}
        if minutes == 0:
            series.append({"labels": labels, "value": _num(s["value"][1])})
        else:
            vals = [v for v in (_num(x[1]) for x in s["values"]) if v is not None]
            if vals:
                series.append({"labels": labels, "min": min(vals), "max": max(vals), "last": vals[-1],
                               "points": len(vals)})
    key = (lambda x: -(x["value"] or 0)) if minutes == 0 else (lambda x: -x["max"])
    series.sort(key=key)
    return {"query": promql, "minutes": minutes, "series": series[:MAX_SERIES],
            "omitted_series": max(0, len(series) - MAX_SERIES)}


def _logql_string(s: str) -> str:
    return json.dumps(s)                                           # a quoted, escaped LogQL string literal


def search_logs(service: str, contains: str | None = None, level: str | None = None, minutes: int = 15,
                limit: int = MAX_LINES, transport=None) -> dict:
    """Log lines of one service in shop, newest first, plus the most common messages in the window."""
    if service not in LOG_SERVICES:
        raise ObserveError(f"unknown service {service!r}; one of {', '.join(LOG_SERVICES)}")
    if level and level.upper() not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ObserveError("level must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
    minutes, limit = max(1, min(minutes, 180)), max(1, min(limit, MAX_LINES))
    selector = f'{{namespace="shop", app="{service}"' + (f', level="{level.upper()}"' if level else "") + "}"
    pipeline = f" |= {_logql_string(contains)}" if contains else ""
    end = time.time_ns()
    window = {"start": str(end - minutes * 60 * 10**9), "end": str(end)}
    with _http(transport) as http:
        lines_r = http.get(f"{LOKI}/query_range", params={"query": selector + pipeline, "limit": limit,
                                                           "direction": "backward", **window})
        # Group by message with ids replaced by <id>: access-log messages contain product ids, and
        # grouping by the raw message hit Loki's 500-series limit (journal 018).
        normalise = ('| label_format msg=`{{ regexReplaceAll "[0-9a-f]{24}" .msg "<id>" }}`')
        top_q = f"topk(8, sum by (msg) (count_over_time({selector}{pipeline} | json {normalise} [{minutes}m])))"
        top_r = http.get(f"{LOKI}/query", params={"query": top_q, "time": str(end)})
    if lines_r.status_code != 200:
        raise ObserveError(f"Loki: HTTP {lines_r.status_code}: {lines_r.text[:300]}")
    lines = []
    for stream in lines_r.json()["data"]["result"]:
        pod = stream["stream"].get("pod")
        for ts, raw in stream["values"]:
            try:
                d = json.loads(raw)
            except ValueError:
                d = {"msg": raw}
            line: dict[str, Any] = {"ts": d.get("ts"), "pod": pod, "level": d.get("level"), "msg": (d.get("msg") or "")[:200]}
            for k in ("error", "status", "path", "duration_ms", "request_id", "trace_id", "dependency"):
                if k in d:
                    line[k] = d[k]
            if d.get("exception"):
                line["exception"] = d["exception"].strip().splitlines()[-1][:200]   # just "ErrorType: message"
            lines.append(line)
    lines.sort(key=lambda x: x.get("ts") or "", reverse=True)
    top: list[dict] = []
    if top_r.status_code == 200:
        top = [{"msg": (t["metric"].get("msg") or "")[:160], "count": int(float(t["value"][1]))}
               for t in top_r.json()["data"]["result"]]
        top.sort(key=lambda t: -t["count"])
    else:                                    # the summary is a bonus: still return the lines
        top = [{"msg": f"(summary unavailable: Loki HTTP {top_r.status_code}; filter by level or text)", "count": 0}]
    return {"service": service, "minutes": minutes, "filter": {"contains": contains, "level": level},
            "most_common_messages": top, "lines": lines[:limit]}
