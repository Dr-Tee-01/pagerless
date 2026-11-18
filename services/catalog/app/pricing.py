"""Pricing rules: the hook points for the deliberate "bad release" builds (step 3.3). TESTING ONLY.

A release is "bad" when its image was BUILT with a BUILD_VARIANT (Dockerfile build-arg):
    docker build --build-arg BUILD_VARIANT=memory-leak -t pagerless/catalog:0.10.1 services/catalog
Normal images are built without it, so these functions do nothing.

Variants (each mimics a classic real-world bad deploy):
  memory-leak     a "recent requests" list with no eviction keeps 512 KB per request -> memory climbs
                  -> the container passes its 192 Mi limit -> OOMKilled (exit 137) -> restarts
  error-spike     ~30% of product reads fail with an unhandled exception -> HTTP 500
  crash-on-start  the release requires a setting nobody configured -> the process exits at startup
                  -> CrashLoopBackOff; the rolling update stalls (old pods keep serving)

Keep it realistic: the module and function names, and the comments ON the lines that fail, appear
in tracebacks the agent will read. Step 3.3's first version was called faults.py with comments like
"bad-release scenario only" on those lines: the logs gave the answer away (journal 015). Explanations
go here, in the docstring, never on the failing line.
"""

import os
import random

from fastapi import FastAPI, Request

VARIANT = os.getenv("BUILD_VARIANT", "")
ENTRY_BYTES = 512 * 1024

_recent_requests: list[bytes] = []


def load_rules() -> None:
    """Startup. crash-on-start: the release reads its rules from a pricing service nobody configured."""
    if VARIANT == "crash-on-start":
        pricing_url = os.environ["CATALOG_PRICING_SERVICE_URL"]
        del pricing_url


def apply_rules() -> None:
    """Every product read. error-spike: about 30% of reads find no matching rule and raise."""
    if VARIANT == "error-spike" and random.random() < 0.3:
        raise RuntimeError("pricing rule not found for product")


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def remember_recent_requests(request: Request, call_next):
        # memory-leak: the list is never trimmed; filled bytes, so the memory really is resident.
        if VARIANT == "memory-leak" and request.url.path not in ("/health", "/ready", "/metrics"):
            _recent_requests.append(b"\x01" * ENTRY_BYTES)
        return await call_next(request)
