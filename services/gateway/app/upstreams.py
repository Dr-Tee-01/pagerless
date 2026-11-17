"""Forwarding requests to the services behind the gateway ("upstreams").

Status codes the gateway produces itself when an upstream misbehaves:
  502 Bad Gateway      the upstream couldn't be reached at all (connection refused, DNS failure)
  504 Gateway Timeout  the upstream was reached but didn't answer in time
An upstream's own errors (404, 409, 503…) are passed through unchanged.
"""

import os

import httpx2

SERVICES = {
    "catalog": ("CATALOG_URL", "http://localhost:8001"),
    "cart": ("CART_URL", "http://localhost:8002"),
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
        try:
            return await self._clients[service].request(method, path, params=params, content=content, headers=headers)
        except httpx2.TimeoutException as exc:
            raise UpstreamTimeout(service) from exc
        except httpx2.HTTPError as exc:  # ConnectError and friends
            raise UpstreamUnreachable(service, type(exc).__name__) from exc

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()
