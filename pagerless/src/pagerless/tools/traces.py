"""Trace tools for the agent (step 7.1): follow a failing request across services.

Why: metrics and logs show that MANY services hurt during an incident (the gateway's 503s, cart's
timeouts…). A trace shows ONE request's path, so it can tell the origin from the victims:
  - the DEEPEST failing span is where it broke (its callers only report the failure upward);
  - the span with the most SELF time (its own duration minus its children's) is where time went.

Tempo is queried through Grafana's datasource proxy (like Loki). Guard rails, as for the other tools:
  - only spans of the shop's services are summarised (Tempo only receives those anyway);
  - attributes are WHITELISTED (no db.statement, no ids): a few safe facts per span;
  - results are summaries, capped (they're re-sent to the model on every later call).
"""

from __future__ import annotations

import os
import time
from collections import defaultdict

import httpx2

GRAFANA = os.getenv("GRAFANA_URL", "http://localhost:8008")
TEMPO = f"{GRAFANA}/api/datasources/proxy/uid/tempo"
TRACE_SERVICES = ("gateway", "cart", "catalog", "orders", "payment", "notifier")
KEEP_ATTRS = ("http.status_code", "http.response.status_code", "error.type", "db.system", "net.peer.name",
              "server.address", "messaging.destination.name")
MAX_TRACES = 5


class TraceError(Exception):
    pass


def _client(transport=None) -> httpx2.Client:
    return httpx2.Client(timeout=15.0, transport=transport)


def _value(v: dict):
    return next(iter(v.values())) if v else None


def _spans(trace: dict) -> list[dict]:
    """Flatten Tempo's trace JSON into simple span dicts."""
    out = []
    for batch in trace.get("batches") or trace.get("resourceSpans") or []:
        res = {a["key"]: _value(a["value"]) for a in batch.get("resource", {}).get("attributes", [])}
        service = res.get("service.name", "?")
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for s in scope.get("spans", []):
                attrs = {a["key"]: _value(a["value"]) for a in s.get("attributes", [])}
                status = s.get("status", {})
                out.append({
                    "id": s["spanId"], "parent": s.get("parentSpanId") or None, "service": service,
                    "name": s["name"][:80], "kind": s.get("kind", "").replace("SPAN_KIND_", "").lower(),
                    "start": int(s["startTimeUnixNano"]), "ms": (int(s["endTimeUnixNano"]) - int(s["startTimeUnixNano"])) / 1e6,
                    "error": status.get("code") == "STATUS_CODE_ERROR",
                    "status_message": (status.get("message") or "")[:80],
                    "attrs": {k: attrs[k] for k in KEEP_ATTRS if k in attrs},
                })
    return out


def summarise(trace: dict) -> dict:
    spans = _spans(trace)
    if not spans:
        return {"spans": 0}
    by_id = {s["id"]: s for s in spans}
    children = defaultdict(list)
    for s in spans:
        if s["parent"] in by_id:
            children[s["parent"]].append(s)
    for s in spans:
        s["self_ms"] = max(s["ms"] - sum(c["ms"] for c in children[s["id"]]), 0.0)
    root = min((s for s in spans if s["parent"] not in by_id), key=lambda s: s["start"])

    def depth(s):
        d = 0
        while s["parent"] in by_id:
            s, d = by_id[s["parent"]], d + 1
        return d

    errors = [s for s in spans if s["error"]]
    deepest = max(errors, key=depth) if errors else None
    slowest = max(spans, key=lambda s: s["self_ms"])
    brief = lambda s: {k: s[k] for k in ("service", "name", "kind", "attrs", "status_message") if s[k]} | {
        "ms": round(s["ms"], 1), "self_ms": round(s["self_ms"], 1)}
    path = []
    if deepest:                                         # the chain from the root down to where it broke
        s = deepest
        while s:
            path.append(f"{s['service']}:{s['name']}")
            s = by_id.get(s["parent"])
        path.reverse()
    return {
        "root": f"{root['service']}:{root['name']}", "duration_ms": round(root["ms"], 1),
        "services": sorted({s["service"] for s in spans}), "spans": len(spans), "error_spans": len(errors),
        "deepest_error": brief(deepest) if deepest else None,
        "error_path": " → ".join(path) if path else None,
        "most_self_time": brief(slowest),
    }


def _search(q: str, minutes: int, limit: int, client) -> list[dict]:
    now = int(time.time())
    r = client.get(f"{TEMPO}/api/search", params={"q": q, "start": now - minutes * 60, "end": now, "limit": limit})
    if r.status_code != 200:
        raise TraceError(f"Tempo search failed: HTTP {r.status_code} {r.text[:200]}")
    return r.json().get("traces", [])


def _trace(found: dict, client) -> dict:
    """Fetch one trace, TIME-BOUNDED (its start ± 1 min): an unbounded lookup makes Tempo scan every block,
    and ~60 of those in a row OOMKilled it (journal 027). An agent tool must not break what it observes."""
    t0 = int(found["startTimeUnixNano"]) // 10**9
    r = client.get(f"{TEMPO}/api/traces/{found['traceID']}", params={"start": t0 - 60, "end": t0 + 120})
    if r.status_code != 200:
        raise TraceError(f"Tempo trace fetch failed: HTTP {r.status_code}")
    return r.json()


def get_traces(service: str, errors_only: bool = True, minutes: int = 10, min_duration_ms: int = 0,
               transport=None) -> dict:
    if service not in TRACE_SERVICES:
        raise TraceError(f"unknown service {service!r}; one of {', '.join(TRACE_SERVICES)}")
    minutes = max(1, min(int(minutes), 60))
    cond = [f'resource.service.name = "{service}"']
    if errors_only:
        cond.append("status = error")
    if min_duration_ms:
        cond.append(f"duration > {int(min_duration_ms)}ms")
    q = "{ " + " && ".join(cond) + " }"
    with _client(transport) as c:
        found = _search(q, minutes, MAX_TRACES, c)
        summaries = [summarise(_trace(t, c)) for t in found[:MAX_TRACES]]
    origins = defaultdict(int)
    for s in summaries:
        if s.get("deepest_error"):
            d = s["deepest_error"]
            origins[f"{d['service']}:{d['name']}" + (f" ({d['attrs'].get('error.type')})" if d["attrs"].get("error.type") else "")] += 1
    return {"query": q, "minutes": minutes, "traces_found": len(found), "summarised": len(summaries),
            "deepest_error_counts": dict(origins), "traces": summaries}


def get_service_graph(minutes: int = 10, sample: int = 20, transport=None) -> dict:
    """Who calls whom, built from a sample of recent traces: calls, errors and latency per edge."""
    minutes = max(1, min(int(minutes), 60))
    edges = defaultdict(lambda: {"calls": 0, "errors": 0, "ms": []})
    with _client(transport) as c:
        found = _search('{ resource.service.name = "gateway" }', minutes, sample, c)
        found += _search("{ status = error }", minutes, sample // 2, c)
        seen = set()
        for t in found:
            if t["traceID"] in seen:
                continue
            seen.add(t["traceID"])
            spans = _spans(_trace(t, c))
            by_id = {s["id"]: s for s in spans}
            for s in spans:
                p = by_id.get(s["parent"])
                if p and p["service"] != s["service"]:
                    e = edges[f"{p['service']} → {s['service']}"]
                    e["calls"] += 1
                    e["errors"] += s["error"]
                    e["ms"].append(s["ms"])
                if s["kind"] == "client" and s["attrs"].get("db.system"):
                    e = edges[f"{s['service']} → {s['attrs']['db.system']}"]
                    e["calls"] += 1
                    e["errors"] += s["error"]
                    e["ms"].append(s["ms"])
    out = []
    for name, e in edges.items():
        ms = sorted(e["ms"])
        out.append({"edge": name, "calls": e["calls"], "errors": e["errors"],
                    "error_rate": round(e["errors"] / e["calls"], 2), "p50_ms": round(ms[len(ms) // 2], 1),
                    "max_ms": round(ms[-1], 1)})
    out.sort(key=lambda x: (-x["error_rate"], -x["max_ms"]))
    return {"minutes": minutes, "traces_sampled": len(seen), "edges": out,
            "note": "built from a SAMPLE of traces (half of them failing ones): rates are indicative, not exact"}
