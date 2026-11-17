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
    client.get("/products/not-an-id")
    access = [r for r in caplog.records if r.name == "access"][-1]
    assert access.trace_id == format(server_span(spans).context.trace_id, "032x")


def test_request_has_a_server_span_and_mongo_child_spans(client, spans):
    client.get("/categories")
    server = server_span(spans)
    assert server.name == "GET /categories"
    mongo = [s for s in spans.get_finished_spans() if db_system(s) == "mongodb"]
    assert mongo, "expected MongoDB spans"
    assert all(m.context.trace_id == server.context.trace_id for m in mongo)  # same trace
