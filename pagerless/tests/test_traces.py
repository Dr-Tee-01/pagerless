"""Trace summaries on a hand-made Tempo trace (no cluster needed)."""

import json

import httpx2

from pagerless.tools import traces


def span(sid, parent, name, start_ms, end_ms, error=False, **attrs):
    return {"spanId": sid, "parentSpanId": parent, "name": name, "kind": "SPAN_KIND_SERVER",
            "startTimeUnixNano": str(int(start_ms * 1e6)), "endTimeUnixNano": str(int(end_ms * 1e6)),
            "status": {"code": "STATUS_CODE_ERROR", "message": "boom"} if error else {},
            "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attrs.items()]}


def batch(service, *spans):
    return {"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
            "scopeSpans": [{"spans": list(spans)}]}


# gateway → cart → redis fails; gateway and cart only report it. db.statement must never come through.
TRACE = {"batches": [
    batch("gateway", span("g1", None, "GET /api/cart", 0, 1800, True)),
    batch("cart", span("c1", "g1", "GET /carts/{cart_id}", 10, 1790, True),
          span("c2", "c1", "GET", 20, 1780, True, **{"db.system": "redis", "error.type": "TimeoutError",
                                                     "db.statement": "GET cart:priya"})),
]}


def test_the_deepest_failing_span_is_the_origin_and_victims_are_its_callers():
    s = traces.summarise(TRACE)
    assert s["deepest_error"]["service"] == "cart" and s["deepest_error"]["attrs"]["db.system"] == "redis"
    assert s["error_path"] == "gateway:GET /api/cart → cart:GET /carts/{cart_id} → cart:GET"
    assert s["most_self_time"]["name"] == "GET" and s["most_self_time"]["self_ms"] > 1700


def test_unsafe_attributes_are_never_returned():
    assert "GET cart:priya" not in json.dumps(traces.summarise(TRACE))


def test_get_traces_asks_tempo_with_traceql_and_a_time_bounded_fetch():
    seen = []

    def handler(request):
        seen.append(request.url)
        if request.url.path.endswith("/api/search"):
            return httpx2.Response(200, json={"traces": [{"traceID": "abc", "startTimeUnixNano": str(1_795_000_000 * 10**9)}]})
        return httpx2.Response(200, json=TRACE)

    out = traces.get_traces("cart", transport=httpx2.MockTransport(handler))
    assert out["query"] == '{ resource.service.name = "cart" && status = error }'
    assert out["deepest_error_counts"] == {"cart:GET (TimeoutError)": 1}
    fetch = [u for u in seen if "/api/traces/" in u.path][0]
    assert fetch.params["start"] == str(1_795_000_000 - 60)                    # never an unbounded lookup


def test_unknown_service_is_refused():
    try:
        traces.get_traces("chaos-daemon")
    except traces.TraceError as e:
        assert "unknown service" in str(e)
    else:
        raise AssertionError("should refuse")
