"""Structured JSON logs + request IDs for this service (step 2.2).

Every log line is ONE JSON object on stdout, e.g.
  {"ts": "2026-11-17T11:40:02.113Z", "level": "ERROR", "service": "cart", "logger": "cart",
   "msg": "redis error on GET /carts/priya: ...", "request_id": "8ac1fd83245a4f5d"}
Kubernetes keeps stdout; Alloy ships it to Loki; Grafana searches it.

Request IDs: the gateway gives every request an X-Request-ID (or keeps the caller's). Each service
reads it, keeps it in a context variable for the duration of the request, writes it into EVERY log
line, sends it on to the services it calls, and returns it in the response. One search for that id
then shows the request's whole journey across services.

Trace ids (step 2.3): every line also carries trace_id/span_id of the active OpenTelemetry span.

Access log: one line per request (method, path, route, status, duration_ms). 5xx -> ERROR, else INFO.
The message uses the ROUTE TEMPLATE ("GET /products/{product_id} -> 500"), never the concrete path:
messages with ids made every product its own message, which broke log grouping in Loki (journal 018).

Unhandled exceptions (journal 015): caught HERE, while the request id and trace are still active,
logged as "unhandled exception" with request_id/trace_id + the traceback, recorded on the trace span,
and answered with a plain 500. (Before, uvicorn logged them after our middleware had exited, with
no request context.)
Probes (/health, /ready) and /metrics are not logged (noise). uvicorn's own access log is disabled.

The same file is copied into catalog, cart and gateway (keep them identical).
"""

import contextvars
import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

REQUEST_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
SKIP_PATHS = {"/health", "/ready", "/metrics"}

_service = "unknown"
_factory_installed = False
# Attributes every LogRecord has; anything else on a record is an "extra" field to output.
# (+ "color_message": uvicorn adds a copy of its message with terminal colour codes; noise in JSON.)
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime", "color_message"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "service": _service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD and not key.startswith("_") and value is not None:
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup(service: str) -> None:
    """Send every log record (ours, uvicorn's, libraries') to stdout as JSON."""
    global _service, _factory_installed
    _service = service

    if not _factory_installed:  # stamp the current request id onto every record when it's created
        previous = logging.getLogRecordFactory()

        def factory(*args, **kwargs):
            record = previous(*args, **kwargs)
            record.request_id = REQUEST_ID.get()
            # step 2.3: the active trace/span, so Grafana can jump from a log line to its trace
            ctx = trace.get_current_span().get_span_context()
            record.trace_id = format(ctx.trace_id, "032x") if ctx.is_valid else None
            record.span_id = format(ctx.span_id, "016x") if ctx.is_valid else None
            return record

        logging.setLogRecordFactory(factory)
        _factory_installed = True

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(os.getenv("LOG_LEVEL", "INFO"))

    for name in ("uvicorn", "uvicorn.error"):  # uvicorn's startup/shutdown messages -> our JSON
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # we write our own, richer access line
    for noisy in ("httpx", "httpx2", "httpcore", "pymongo"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def install(app: FastAPI) -> None:
    """Request id + one access-log line per request."""
    access = logging.getLogger("access")
    errors = logging.getLogger("unhandled")

    @app.middleware("http")
    async def request_id_and_access_log(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        token = REQUEST_ID.set(request_id)
        request.state.request_id = request_id
        started = time.perf_counter()
        status = 500
        try:
            try:
                response = await call_next(request)
            except Exception as exc:  # noqa: BLE001 - log with context, answer 500, never crash the server
                route = request.scope.get("route")
                errors.exception("unhandled exception", extra={
                    "method": request.method, "path": request.url.path, "route": route.path if route else None,
                    "error": f"{type(exc).__name__}: {exc}"})
                span = trace.get_current_span()
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                response = JSONResponse({"detail": "internal server error"}, status_code=500)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            if request.url.path not in SKIP_PATHS:
                route = request.scope.get("route")
                template = route.path if route else "<unmatched>"
                access.log(
                    logging.ERROR if status >= 500 else logging.INFO,
                    "%s %s -> %s", request.method, template, status,
                    extra={"method": request.method, "path": request.url.path,
                           "route": route.path if route else None, "status": status,
                           "duration_ms": round((time.perf_counter() - started) * 1000, 1)},
                )
            REQUEST_ID.reset(token)
