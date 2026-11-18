"""Forwarding requests to the services behind the gateway ("upstreams").

Status codes the gateway produces itself when an upstream misbehaves:
  502 Bad Gateway      the upstream couldn't be reached at all (connection refused, DNS failure)
  504 Gateway Timeout  the upstream was reached but didn't answer in time
An upstream's own errors (404, 409, 503…) are passed through unchanged.
"""

import os
import time

import httpx2
from prometheus_client import Counter, Histogram

from app import tracing

# How the gateway's calls to each upstream went (step 2.1). outcome: 2xx/3xx/4xx/5xx/timeout/unreachable
UPSTREAM_REQUESTS = Counter("upstream_requests_total", "Calls from the gateway to an upstream", ["upstream", "outcome"])
UPSTREAM_DURATION = Histogram(
    "upstream_request_duration_seconds", "Time the upstream took to answer", ["upstream"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)

SERVICES = {
    "catalog": ("CATALOG_URL", "http://localhost:8001"),
    "cart": ("CART_URL", "http://localhost:8002"),
    "orders": ("ORDERS_URL", "http://localhost:8010"),
}


class UpstreamUnreachable(Exception):
    def __init__(self, service: str, reason: str) -> None:
        super().__init__(f"{service} unreachable: {reason}")
        self.service = service


class UpstreamTimeout(Exception):
    def __init__(self, service: str) -> None:
        super().__init__(f"{service} timed out")
        self.service = service


class Upstreams:
    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        # `transport` lets tests plug in a fake network (httpx2.MockTransport).
        timeout = float(os.getenv("UPSTREAM_TIMEOUT_SECONDS", "3"))
        self._clients = {
            name: httpx2.AsyncClient(base_url=os.getenv(env, default), timeout=timeout, transport=transport)
            for name, (env, default) in SERVICES.items()
        }

    async def forward(
        self,
        service: str,
        method: str,
        path: str,
        *,
        params=None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx2.Response:
        started = time.perf_counter()
        # step 2.3: one CLIENT span per upstream call; its `traceparent` header continues the trace upstream
        with tracing.client_span(service, method, path) as (span, trace_headers):
            try:
                response = await self._clients[service].request(
                    method, path, params=params, content=content, headers={**(headers or {}), **trace_headers})
            except httpx2.TimeoutException as exc:
                UPSTREAM_REQUESTS.labels(service, "timeout").inc()
                tracing.record_failure(span, exc)   # e.g. ConnectTimeout vs ReadTimeout
                raise UpstreamTimeout(service) from exc
            except httpx2.HTTPError as exc:  # ConnectError and friends
                UPSTREAM_REQUESTS.labels(service, "unreachable").inc()
                tracing.record_failure(span, exc)
                raise UpstreamUnreachable(service, type(exc).__name__) from exc
            finally:
                UPSTREAM_DURATION.labels(service).observe(time.perf_counter() - started)
            tracing.record_response(span, response.status_code)
        UPSTREAM_REQUESTS.labels(service, f"{response.status_code // 100}xx").inc()
        return response

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()
