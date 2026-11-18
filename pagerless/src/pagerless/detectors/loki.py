"""Read logs and log counts from Loki through Grafana's datasource proxy (http://localhost:8008)."""

import os
import time

import httpx2

BASE = "/api/datasources/proxy/uid/loki/loki/api/v1"


def _get(path: str, params: dict) -> dict:
    url = os.getenv("GRAFANA_URL", "http://localhost:8008")
    for attempt in range(2):
        r = httpx2.get(f"{url}{BASE}/{path}", params=params, timeout=60)
        if r.status_code in (502, 504) and attempt == 0:      # Grafana's proxy timed out: try once more
            time.sleep(2)
            continue
        r.raise_for_status()
        return r.json()["data"]


def count_series(logql: str, start: float, end: float, step: float = 60.0,
                 slice_s: float = 1800) -> list[tuple[dict, list[tuple[float, float]]]]:
    """A LogQL METRIC query (e.g. sum by (msg) (count_over_time(...[1m]))): Loki aggregates server-side.
    Asked in 30-minute slices (an hour of JSON-parsed shop logs times out Grafana's proxy)."""
    merged: dict[tuple, list[tuple[float, float]]] = {}
    t = start
    while t < end:
        t1 = min(t + slice_s, end)
        data = _get("query_range", {"query": logql, "start": int(t * 1e9), "end": int(t1 * 1e9), "step": f"{int(step)}s"})
        for s in data["result"]:
            merged.setdefault(tuple(sorted(s["metric"].items())), []).extend((float(x), float(v)) for x, v in s["values"])
        t = t1 + step                                     # don't count the boundary minute twice
    return [(dict(k), sorted(v)) for k, v in merged.items()]


def lines(logql: str, start: float, end: float, limit: int = 1000, slice_s: float = 600) -> list[tuple[float, dict, str]]:
    """Raw log lines (oldest first), in 10-minute slices of 1,000-line pages: a busy range, or lines with
    long tracebacks (before the 2026-11-18 logging fix), times out Grafana's proxy."""
    out, t = [], start
    while t < end:
        out += _lines(logql, t, min(t + slice_s, end), limit)
        t += slice_s
    return out


def _lines(logql: str, start: float, end: float, limit: int) -> list[tuple[float, dict, str]]:
    out, cursor = [], int(start * 1e9)
    while cursor < int(end * 1e9):
        data = _get("query_range", {"query": logql, "start": cursor, "end": int(end * 1e9), "limit": limit, "direction": "forward"})
        batch = [(int(ts), s["stream"], line) for s in data["result"] for ts, line in s["values"]]
        if not batch:
            break
        batch.sort(key=lambda x: x[0])
        out += [(ts / 1e9, labels, line) for ts, labels, line in batch]
        if len(batch) < limit:
            break
        cursor = batch[-1][0] + 1
    return out
