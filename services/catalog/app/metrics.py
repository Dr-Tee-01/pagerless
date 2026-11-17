"""RED metrics (Rate, Errors, Duration) for this service, in Prometheus format (step 2.1).

Prometheus visits http://<pod>:<METRICS_PORT>/metrics every 15 s and records these numbers:
  http_requests_total{method, route, status}         counter: requests handled
  http_request_duration_seconds{method, route}       histogram: how long they took
  http_requests_in_progress                          gauge: being handled right now
  dependency_errors_total{dependency, kind}          counter: failed calls to Mongo/Redis/catalog
plus the built-in process_* metrics (CPU seconds, memory) from prometheus_client.

`route` is the route TEMPLATE ("/products/{product_id}"), never the raw path: one time series
per product id would explode Prometheus ("high cardinality").
Probe and metrics endpoints are skipped so RED reflects real traffic, not Kubernetes checking in.

The same file is copied into catalog, cart and gateway (keep them identical).
"""

import os
import time

from fastapi import FastAPI, Request
from prometheus_client import Counter, Gauge, Histogram, start_http_server
from starlette.routing import Match

REQUESTS = Counter("http_requests_total", "HTTP requests handled", ["method", "route", "status"])
DURATION = Histogram(
    "http_request_duration_seconds",
    "Time to handle an HTTP request",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
IN_PROGRESS = Gauge("http_requests_in_progress", "HTTP requests being handled right now")
DEPENDENCY_ERRORS = Counter("dependency_errors_total", "Failed calls to a dependency", ["dependency", "kind"])

SKIP_PATHS = {"/health", "/ready", "/metrics"}


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    if route is not None:
        return route.path
    for candidate in request.app.routes:  # e.g. 404/405: no route was selected
        match, _ = candidate.matches(request.scope)
        if match == Match.FULL:
            return candidate.path
    return "unmatched"


def install(app: FastAPI) -> None:
    """Measure every request handled by `app`."""

    @app.middleware("http")
    async def record_red_metrics(request: Request, call_next):
        if request.url.path in SKIP_PATHS:
            return await call_next(request)
        started = time.perf_counter()
        IN_PROGRESS.inc()
        status = 500  # if the app crashes before answering
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            IN_PROGRESS.dec()
            route = _route_template(request)
            REQUESTS.labels(request.method, route, str(status)).inc()
            DURATION.labels(request.method, route).observe(time.perf_counter() - started)


def start_server_from_env() -> None:
    """Serve /metrics on METRICS_PORT (set in Kubernetes). Not set (tests, local runs) = off."""
    port = os.getenv("METRICS_PORT")
    if port:
        start_http_server(int(port))
