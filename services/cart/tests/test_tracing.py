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
    client.get("/carts/alice")
    access = [r for r in caplog.records if r.name == "access"][-1]
    assert access.trace_id == format(server_span(spans).context.trace_id, "032x")


def test_redis_calls_are_spans_in_the_same_trace(client, spans):
    client.get("/carts/alice")
    server = server_span(spans)
    assert server.name == "GET /carts/{cart_id}"
    redis_spans = [s for s in spans.get_finished_spans() if db_system(s) == "redis"]
    assert redis_spans and all(r.context.trace_id == server.context.trace_id for r in redis_spans)


def test_catalog_client_sends_traceparent(spans):
    import asyncio

    import httpx2

    from app.catalog_client import Catalog

    seen = {}

    def handler(request):
        seen["traceparent"] = request.headers.get("traceparent")
        return httpx2.Response(404)

    async def call():
        catalog = Catalog(transport=httpx2.MockTransport(handler))
        with trace.get_tracer("test").start_as_current_span("parent") as parent:
            await catalog.get_product("p1")
        await catalog.aclose()
        return parent

    parent = asyncio.run(call())
    client_span = next(s for s in spans.get_finished_spans() if s.kind == SpanKind.CLIENT and s.name == "GET catalog")
    # traceparent = 00-<trace id>-<span id of the client span>-<flags>
    # flags: bit 1 = sampled; bit 2 = "random trace id" (newer W3C spec), so "01" or "03" (journal 012)
    version, trace_id, span_id, flags = seen["traceparent"].split("-")
    assert (version, trace_id, span_id) == ("00", format(parent.get_span_context().trace_id, "032x"), format(client_span.context.span_id, "016x"))
    assert int(flags, 16) & 0x01  # sampled
