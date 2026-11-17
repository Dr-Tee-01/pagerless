import logging

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

import app.main  # noqa: F401  (sets up the tracer provider)

# Collect finished spans in memory so tests can inspect them.
_exporter = InMemorySpanExporter()
trace.get_tracer_provider().add_span_processor(SimpleSpanProcessor(_exporter))


@pytest.fixture
def spans():
    _exporter.clear()
    yield _exporter


def server_span(spans):
    return next(s for s in spans.get_finished_spans() if s.kind == SpanKind.SERVER)


def db_system(span):
    return span.attributes.get("db.system") or span.attributes.get("db.system.name")


def test_log_lines_carry_the_trace_id(client, spans, caplog):
    caplog.set_level(logging.INFO, logger="access")
    client.get("/api/products/missing")
    access = [r for r in caplog.records if r.name == "access"][-1]
    assert access.trace_id == format(server_span(spans).context.trace_id, "032x")


def test_upstream_call_is_a_client_span_and_forwards_traceparent(client, network, spans):
    client.get("/api/categories")
    server = server_span(spans)
    upstream = next(s for s in spans.get_finished_spans() if s.kind == SpanKind.CLIENT and s.name == "GET catalog")
    assert upstream.parent.span_id == server.context.span_id                     # child of the request
    # traceparent = 00-<trace id>-<span id>-<flags>; flags bit 1 = sampled (bit 2 = random trace id)
    version, trace_id, span_id, flags = network.requests[-1].headers["traceparent"].split("-")
    assert (version, trace_id, span_id) == ("00", format(server.context.trace_id, "032x"), format(upstream.context.span_id, "016x"))
    assert int(flags, 16) & 0x01
    assert upstream.attributes["http.response.status_code"] == 200


def test_timeout_records_the_exact_error_type(client, spans):
    client.get("/api/products/boom-timeout")
    upstream = next(s for s in spans.get_finished_spans() if s.kind == SpanKind.CLIENT and s.name == "GET catalog")
    assert upstream.status.status_code == StatusCode.ERROR
    assert upstream.attributes["error.type"] == "ReadTimeout"   # not just "timeout": WHICH phase timed out
