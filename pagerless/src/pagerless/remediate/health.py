"""Is the shop healthier or sicker than before the action? (step 8.3, ADR-0034)

A snapshot = what customers feel (the gateway's 5xx ratio and p95 latency, over the last `window_s`)
+ whether the changed Deployment has all its pods Ready. Prometheus at PROMETHEUS_URL (localhost:8009).

Closed-loop control, like a thermostat: act, wait for the effect, measure, correct. The wait matters:
metrics are scraped every 30 s and rates need two samples, so "after" must be measured over a window that
starts after the action took effect, never one that still contains the old pods' numbers.
"""

from __future__ import annotations

import os
from typing import Any

import httpx2

WORSE_RATIO_MIN, WORSE_P95_MIN_S = 0.01, 0.5          # below these nothing counts as "worse"


def _q(promql: str) -> float | None:
    url = os.getenv("PROMETHEUS_URL", "http://localhost:8009")
    r = httpx2.get(f"{url}/api/v1/query", params={"query": promql}, timeout=10)
    r.raise_for_status()
    res = r.json()["data"]["result"]
    if not res:
        return None
    v = float(res[0]["value"][1])
    return None if v != v else v                         # NaN (0/0, no traffic) → None


def snapshot(window_s: int = 60) -> dict[str, Any]:
    w = f"{int(window_s)}s"
    rps = _q(f'sum(rate(http_requests_total{{app="gateway"}}[{w}]))') or 0.0
    err = _q(f'sum(rate(http_requests_total{{app="gateway",status=~"5.."}}[{w}])) or vector(0)') or 0.0
    p95 = _q(f'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{app="gateway"}}[{w}])))')
    return {"window_s": window_s, "rps": round(rps, 2), "error_ratio": round(err / rps, 4) if rps else 0.0,
            "p95_s": round(p95, 3) if p95 is not None else None}


def compare(before: dict, after: dict) -> tuple[str, list[str]]:
    """→ ("worse" | "ok", reasons). Thresholds are relative AND absolute: 0.1 % → 0.3 % errors is
    "tripled" but nobody is paged for it; 0 → 19 % is worse by any measure."""
    reasons = []
    b, a = before.get("error_ratio") or 0.0, after.get("error_ratio") or 0.0
    if a >= WORSE_RATIO_MIN and a > max(2 * b, b + 0.02):
        reasons.append(f"gateway errors {b:.1%} → {a:.1%}")
    bp, ap = before.get("p95_s"), after.get("p95_s")
    if ap is not None and ap >= WORSE_P95_MIN_S and ap > max(1.5 * (bp or 0), (bp or 0) + 0.3):
        reasons.append(f"gateway p95 {bp if bp is not None else '?'} s → {ap} s")
    if after.get("target_ready") is False:
        reasons.append(f"{after.get('target')}: not all pods Ready ({after.get('ready')}/{after.get('want')})")
    return ("worse" if reasons else "ok"), reasons or [
        f"gateway errors {b:.1%} → {a:.1%}, p95 {bp} s → {ap} s: not worse"]
