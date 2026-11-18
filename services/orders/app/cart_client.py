"""Talking to the cart service over HTTP (same pattern as cart → catalog).

Checkout reads the cart (a hard dependency: no cart, no order) and empties it afterwards
(best effort: an order with a cart that wasn't emptied is still a valid order).
Timeouts shrink inward: gateway → orders 3 s > orders → cart 1.5 s (read) / 0.5 s (clear).
"""

import os

import httpx2

from app import tracing
from app.logs import REQUEST_ID


class CartUnavailable(Exception):
    """cart didn't answer, timed out, or returned a server error."""


class Cart:
    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._client = httpx2.AsyncClient(base_url=os.getenv("CART_URL", "http://localhost:8002"),
                                          timeout=1.5, transport=transport)

    async def _call(self, method: str, path: str, timeout: float = 1.5) -> httpx2.Response:
        request_id = REQUEST_ID.get()
        headers = {"X-Request-ID": request_id} if request_id else {}
        with tracing.client_span("cart", method, path) as (span, trace_headers):
            try:
                response = await self._client.request(method, path, headers={**headers, **trace_headers}, timeout=timeout)
            except httpx2.HTTPError as exc:
                tracing.record_failure(span, exc)
                raise CartUnavailable(f"{type(exc).__name__}: {exc}") from exc
            tracing.record_response(span, response.status_code)
        if response.status_code >= 500:
            raise CartUnavailable(f"cart returned HTTP {response.status_code}")
        return response

    async def get(self, cart_id: str) -> dict:
        return (await self._call("GET", f"/carts/{cart_id}")).json()

    async def clear(self, cart_id: str) -> None:
        await self._call("DELETE", f"/carts/{cart_id}", timeout=0.5)

    async def aclose(self) -> None:
        await self._client.aclose()
