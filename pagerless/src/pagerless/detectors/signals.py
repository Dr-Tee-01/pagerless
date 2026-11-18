"""What the baseline detector watches (step 6.1): the gateway's RED signals plus each backend's latency.

Only shop metrics: never chaos-mesh series (same rule as the agent's tools, concept 19).
Floors are in the signal's own unit: below them a change isn't worth paging anyone about.
"""

from pagerless.detectors.baseline import Signal


def _p95(app: str) -> str:
    return f'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{namespace="shop", app="{app}"}}[1m])))'


SIGNALS = [
    Signal("gateway_rps", 'sum(rate(http_requests_total{namespace="shop", app="gateway"}[1m]))',
           direction="down", rel_floor=0.15, abs_floor=0.5, unit="req/s"),
    Signal("gateway_5xx_ratio",
           # "or vector(0)": with NO 5xx at all the numerator has no series and the ratio would be empty
           '(sum(rate(http_requests_total{namespace="shop", app="gateway", status=~"5.."}[1m])) or vector(0)) '
           '/ sum(rate(http_requests_total{namespace="shop", app="gateway"}[1m]))',
           direction="up", rel_floor=0.0, abs_floor=0.01, unit="ratio"),
    Signal("gateway_p95", _p95("gateway"), direction="up", abs_floor=0.02, unit="s"),
    Signal("catalog_p95", _p95("catalog"), direction="up", abs_floor=0.02, unit="s"),
    Signal("cart_p95", _p95("cart"), direction="up", abs_floor=0.02, unit="s"),
    Signal("orders_p95", _p95("orders"), direction="up", abs_floor=0.05, unit="s"),
]
BY_NAME = {s.name: s for s in SIGNALS}
