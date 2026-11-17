"""Talking to the catalog service over HTTP.

cart -> catalog is ShopVerse's first service-to-service call. If catalog is down,
cart can't ADD items (it can't check the product), but it can still SHOW carts:
"graceful degradation". Later, Pagerless must tell "cart is broken" from
"cart is failing because catalog is broken".
"""

import os

import httpx2


class CatalogUnavailable(Exception):
    """catalog didn't answer, timed out, or returned a server error."""


class Catalog:
    def __init__(self) -> None:
        base_url = os.getenv("CATALOG_URL", "http://localhost:8001")
        # 2 s timeout: a slow catalog shouldn't freeze cart's requests.
        self._client = httpx2.AsyncClient(base_url=base_url, timeout=2.0)

    async def get_product(self, product_id: str) -> dict | None:
        """The product as catalog returns it, or None if catalog says it doesn't exist."""
        try:
            response = await self._client.get(f"/products/{product_id}")
        except httpx2.HTTPError as exc:  # connection refused, timeout, DNS failure...
            raise CatalogUnavailable(f"{type(exc).__name__}: {exc}") from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise CatalogUnavailable(f"catalog returned HTTP {response.status_code}")
        return response.json()

    async def aclose(self) -> None:
        await self._client.aclose()
