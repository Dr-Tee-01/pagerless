"""Distributed tracing with OpenTelemetry (step 2.3).

A TRACE is the timeline of one request across all services; each step in it is a SPAN
(name, start, duration, attributes, parent). Spans are sent to Tempo; Grafana draws them.

What creates spans:
  - incoming HTTP requests: FastAPI instrumentation (one SERVER span per request)
  - MongoDB / Redis calls: pymongo / redis instrumentation (CLIENT spans)
  - outgoing HTTP calls made with httpx2: client_span() below. httpx2 has no OpenTelemetry
    instrumentation, so we create the span AND inject the W3C `traceparent` header ourselves;
    that header is how the next service continues the same trace.

Export: only if OTEL_EXPORTER_OTLP_ENDPOINT is set (Kubernetes). Without it (tests, local runs)
spans are still created (tests inspect them) but sent nowhere.

The same file is copied into catalog, cart and gateway (keep them identical).
"""

import os
from contextlib import contextmanager

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.propagate import inject
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode

tracer = trace.get_tracer("pagerless")


def setup(service: str, app: FastAPI, instrument: tuple[str, ...] = ()) -> None:
    """Create the tracer provider, trace incoming requests, and instrument the given libraries
    ("pymongo", "redis"). Call AFTER metrics.install/logs.install so the tracing middleware is
    outermost and every log line of a request carries its trace id."""
    provider = TracerProvider(resource=Resource.create({"service.name": service, "service.namespace": "shopverse"}))
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        # Batch: spans are queued and sent in the background, never slowing a request down.
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces")))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="/health,/ready,/metrics",   # probes: no traces (noise)
        exclude_spans=["receive", "send"],         # skip low-level ASGI message spans
    )
    if "pymongo" in instrument:
        from opentelemetry.instrumentation.pymongo import PymongoInstrumentor

        PymongoInstrumentor().instrument(tracer_provider=provider)
    if "redis" in instrument:
        from opentelemetry.instrumentation.redis import RedisInstrumentor

        RedisInstrumentor().instrument(tracer_provider=provider)


@contextmanager
def client_span(peer: str, method: str, path: str):
    """A CLIENT span for an outgoing HTTP call to `peer`, plus the headers that carry the trace on.

        with tracing.client_span("catalog", "GET", "/products/123") as (span, headers):
            response = await client.get("/products/123", headers=headers)
            tracing.record_response(span, response.status_code)
    """
    attributes = {"http.request.method": method, "server.address": peer, "peer.service": peer, "url.path": path}
    with tracer.start_as_current_span(f"{method} {peer}", kind=SpanKind.CLIENT, attributes=attributes) as span:
        headers: dict[str, str] = {}
        inject(headers)  # adds `traceparent` (trace id + this span's id) for the next service
        yield span, headers


def record_response(span: trace.Span, status_code: int) -> None:
    span.set_attribute("http.response.status_code", status_code)
    if status_code >= 500:
        span.set_status(Status(StatusCode.ERROR, f"HTTP {status_code}"))


def record_failure(span: trace.Span, exc: BaseException) -> None:
    """Mark the span failed and remember the EXACT exception type (e.g. ConnectTimeout vs ReadTimeout)."""
    span.set_attribute("error.type", type(exc).__name__)
    span.record_exception(exc)
    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))


def current_trace_ids() -> tuple[str, str] | None:
    """(trace_id, span_id) of the span active right now, as hex strings, or None."""
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
