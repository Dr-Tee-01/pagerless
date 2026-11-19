"""Prometheus queries: is the shop healthy (steady state), and what did a run cost (impact)?"""

import json
import os
import urllib.parse
import urllib.request

PROM = os.getenv("PROMETHEUS_URL", "http://localhost:8009")

# Steady state uses a SHORT window (30 s = two 15 s scrapes). With [1m] the gate kept "seeing" errors
# for up to a minute after they stopped, inflating time-to-recover, the number SRE-Bench grades
# (journal 014: partition-catalog-mongo "recovered" 61 s after the fault was removed).
GATEWAY_RPS = 'sum(rate(http_requests_total{app="gateway"}[30s]))'
GATEWAY_5XX = 'sum(rate(http_requests_total{app="gateway",status=~"5.."}[30s])) or vector(0)'
NOT_READY = ('(sum(kube_pod_status_ready{namespace="shop",condition="false"} * on (namespace, pod) group_left() '
             'kube_pod_status_phase{namespace="shop",phase="Running"}) or vector(0)) '
             '+ (sum(kube_pod_status_phase{namespace="shop",phase="Pending"}) or vector(0))')


def instant(query: str, at: float | None = None) -> list[dict]:
    params = {"query": query}
    if at is not None:
        params["time"] = f"{at:.3f}"
    url = f"{PROM}/api/v1/query?" + urllib.parse.urlencode(params)
    return json.load(urllib.request.urlopen(url, timeout=10))["data"]["result"]


def scalar(query: str, at: float | None = None) -> float:
    return sum(float(r["value"][1]) for r in instant(query, at) if r["value"][1] not in ("NaN", "+Inf", "-Inf"))


def by_label(query: str, label_names: tuple[str, ...], at: float | None = None) -> dict[str, float]:
    out = {}
    for r in instant(query, at):
        value = r["value"][1]
        if value in ("NaN", "+Inf", "-Inf"):
            continue
        key = "/".join(r["metric"].get(l, "") for l in label_names)
        out[key] = round(float(value), 3)
    return out


def steady_state() -> dict:
    """The shop is 'steady' when shoppers are active, errors are ~0 and every pod is ready."""
    state = {
        "gateway_rps": round(scalar(GATEWAY_RPS), 2),
        "gateway_5xx_per_s": round(scalar(GATEWAY_5XX), 3),
        "pods_not_ready": int(scalar(NOT_READY)),
    }
    state["ok"] = state["gateway_rps"] > 0.5 and state["gateway_5xx_per_s"] < 0.05 and state["pods_not_ready"] == 0
    return state


def impact(start: float, end: float) -> dict:
    """What the run cost, measured over [start, end] (from injection to recovery)."""
    window = max(int(end - start), 30)
    w = f"{window}s"
    return {
        "window_seconds": window,
        "gateway_requests": round(scalar(f'sum(increase(http_requests_total{{app="gateway"}}[{w}]))', end)),
        "gateway_5xx": round(scalar(f'sum(increase(http_requests_total{{app="gateway",status=~"5.."}}[{w}])) or vector(0)', end)),
        "gateway_5xx_by_status": by_label(f'sum by (status) (increase(http_requests_total{{app="gateway",status=~"5.."}}[{w}]))', ("status",), end),
        "peak_p95_ms_by_service": by_label(
            f'max_over_time((histogram_quantile(0.95, sum by (le, app) (rate(http_request_duration_seconds_bucket[1m]))) * 1000)[{w}:15s])',
            ("app",), end),
        "dependency_errors": by_label(
            f'sum by (app, dependency, kind) (increase(dependency_errors_total[{w}])) > 0', ("app", "dependency", "kind"), end),
        "upstream_failures": by_label(
            f'sum by (upstream, outcome) (increase(upstream_requests_total{{outcome!~"2xx|4xx"}}[{w}])) > 0', ("upstream", "outcome"), end),
        "peak_cpu_throttled_pct_by_pod": by_label(
            f'max_over_time((100 * sum by (pod) (rate(container_cpu_cfs_throttled_periods_total{{namespace="shop",container!=""}}[1m])) '
            f'/ clamp_min(sum by (pod) (rate(container_cpu_cfs_periods_total{{namespace="shop",container!=""}}[1m])), 1e-9))[{w}:15s]) > 5',
            ("pod",), end),
        "peak_pods_not_ready": int(scalar(f'max_over_time(({NOT_READY})[{w}:15s])', end)),
        # Step 9.1: HOW LONG some shop pod was not ready (15 s samples): a few-second blip during a rolling
        # update is caught by the sampling only sometimes; an outage lasts many samples.
        "not_ready_seconds": 15 * int(scalar(f'count_over_time((({NOT_READY}) > 0)[{w}:15s]) or vector(0)', end)),
        # Step 3.3 (bad deploys): crashes and OOM kills, per pod
        "container_restarts_by_pod": by_label(
            f'sum by (pod) (increase(kube_pod_container_status_restarts_total{{namespace="shop"}}[{w}])) > 0', ("pod",), end),
        "oom_killed_pods": sorted(by_label(
            f'max by (pod) (max_over_time(kube_pod_container_status_last_terminated_reason{{namespace="shop",reason="OOMKilled"}}[{w}])) > 0',
            ("pod",), end)),
        "peak_memory_mib_by_pod": by_label(
            f'max by (pod) (max_over_time(container_memory_working_set_bytes{{namespace="shop",container!="",container!="POD"}}[{w}])) / 1048576 > 100',
            ("pod",), end),
    }
