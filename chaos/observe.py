"""Summarise what Prometheus saw during a time window: the "fingerprint" of an experiment (step 3.1).

    python3 chaos/observe.py <start_unix> <end_unix>

Prints, for the window, the PEAK of each key signal (and the baseline from the 2 minutes before
it), so you can see what an injected failure did to the shop. Uses Prometheus at localhost:8009.
"""

import json
import sys
import urllib.parse
import urllib.request

PROM = "http://localhost:8009/api/v1/query_range"

SIGNALS = [
    ("gateway requests/s", 'sum(rate(http_requests_total{app="gateway"}[1m]))', []),
    ("gateway 5xx/s by status", 'sum by (status) (rate(http_requests_total{app="gateway",status=~"5.."}[1m]))', ["status"]),
    ("p95 latency ms by service", 'histogram_quantile(0.95, sum by (le, app) (rate(http_request_duration_seconds_bucket[1m]))) * 1000', ["app"]),
    ("gateway → upstream failures/s", 'sum by (upstream, outcome) (rate(upstream_requests_total{outcome!~"2xx|4xx"}[1m]))', ["upstream", "outcome"]),
    ("dependency errors/s", 'sum by (app, dependency, kind) (rate(dependency_errors_total[1m]))', ["app", "dependency", "kind"]),
    ("rate limiter fail_open/s", 'sum(rate(ratelimit_decisions_total{outcome="fail_open"}[1m]))', []),
    ("CPU throttled % by pod", '100 * sum by (pod) (rate(container_cpu_cfs_throttled_periods_total{namespace="shop",container!=""}[1m])) '
                               '/ clamp_min(sum by (pod) (rate(container_cpu_cfs_periods_total{namespace="shop",container!=""}[1m])), 1e-9)', ["pod"]),
    ("pods not ready", 'sum(kube_pod_status_ready{namespace="shop",condition="false"} * on (namespace, pod) group_left() '
                       'kube_pod_status_phase{namespace="shop",phase="Running"}) or vector(0)', []),
    ("container restarts (shop)", 'sum(kube_pod_container_status_restarts_total{namespace="shop"})', []),
]


def query_range(expr: str, start: float, end: float) -> list:
    params = {"query": expr, "start": start, "end": end, "step": "15"}
    return json.load(urllib.request.urlopen(PROM + "?" + urllib.parse.urlencode(params)))["data"]["result"]


def peaks(expr: str, start: float, end: float, labels: list) -> dict:
    out = {}
    for series in query_range(expr, start, end):
        values = [float(v) for _, v in series["values"] if v not in ("NaN", "+Inf", "-Inf")]
        if values:
            name = " ".join(f"{l}={series['metric'].get(l, '')}" for l in labels) or "total"
            out[name] = max(values)
    return out


def main() -> None:
    start, end = float(sys.argv[1]), float(sys.argv[2])
    print(f"  {'signal':<34} {'series':<52} {'baseline':>10} {'PEAK':>10}")
    for title, expr, labels in SIGNALS:
        during = peaks(expr, start, end, labels)
        before = peaks(expr, start - 120, start, labels)
        for name in sorted(set(during) | set(before)):
            b, d = before.get(name, 0.0), during.get(name, 0.0)
            if d < 0.01 and b < 0.01:
                continue  # nothing happened on this series
            flag = "  ◀" if d > max(b * 2, b + 1) else ""
            print(f"  {title:<34} {name[:52]:<52} {b:>10.2f} {d:>10.2f}{flag}")


if __name__ == "__main__":
    main()
