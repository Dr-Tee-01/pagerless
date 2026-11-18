"""Read a signal's history from Prometheus (range query). Default http://localhost:8009 (the kind port)."""

import os

import httpx2


def range_query(promql: str, start: float, end: float, step: float = 30.0) -> list[tuple[float, float]]:
    url = os.getenv("PROMETHEUS_URL", "http://localhost:8009")
    r = httpx2.get(f"{url}/api/v1/query_range", params={"query": promql, "start": start, "end": end, "step": step},
                   timeout=30)
    r.raise_for_status()
    result = r.json()["data"]["result"]
    if not result:
        return []
    return [(float(t), float(v)) for t, v in result[0]["values"]]
