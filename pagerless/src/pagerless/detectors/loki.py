"""Read logs and log counts from Loki through Grafana's datasource proxy (http://localhost:8008)."""

import os

import httpx2

BASE = "/api/datasources/proxy/uid/loki/loki/api/v1"


def _get(path: str, params: dict) -> dict:
    url = os.getenv("GRAFANA_URL", "http://localhost:8008")
    r = httpx2.get(f"{url}{BASE}/{path}", params=params, timeout=60)
    r.raise_for_status()
    return r.json()["data"]


def count_series(logql: str, start: float, end: float, step: float = 60.0) -> list[tuple[dict, list[tuple[float, float]]]]:
    """A LogQL METRIC query (e.g. sum by (msg) (count_over_time(...[1m]))): Loki aggregates server-side."""
    data = _get("query_range", {"query": logql, "start": int(start * 1e9), "end": int(end * 1e9), "step": f"{int(step)}s"})
    return [(s["metric"], [(float(t), float(v)) for t, v in s["values"]]) for s in data["result"]]


def lines(logql: str, start: float, end: float, limit: int = 5000) -> list[tuple[float, dict, str]]:
    """Raw log lines (oldest first), paging forward when a window holds more than `limit`."""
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
