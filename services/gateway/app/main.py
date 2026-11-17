"""gateway: ShopVerse's single front door.

Public API (everything a customer may do; nothing else is reachable):
  GET    /api/products                    -> catalog GET /products   (query params passed through)
  GET    /api/products/{id}               -> catalog GET /products/{id}
  GET    /api/categories                  -> catalog GET /categories
  GET    /api/cart                        -> cart GET    /carts/{user}
  POST   /api/cart/items                  -> cart POST   /carts/{user}/items
  PUT    /api/cart/items/{product_id}     -> cart PUT    /carts/{user}/items/{product_id}
  DELETE /api/cart/items/{product_id}     -> cart DELETE /carts/{user}/items/{product_id}
  DELETE /api/cart                        -> cart DELETE /carts/{user}
Creating/changing/deleting PRODUCTS is deliberately not exposed (admin-only, later).

"Who is the user?" comes from the X-User-Id header. The gateway turns it into the cart id,
so a customer can only ever reach THEIR OWN cart. (Stand-in for real login/JWT; see open questions.)

Every response gets an X-Request-ID (new, or the caller's), which is also sent to the upstream,
so one request can be followed across all services' logs. Every /api request is rate-limited.

Ops endpoints: /health (liveness), /ready (readiness), /status (dependency overview for humans).
"""

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app import metrics
from app.ratelimit import Decision, RateLimiter
from app.upstreams import Upstreams, UpstreamTimeout, UpstreamUnreachable

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("gateway")

USER_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@asynccontextmanager
async def lifespan(app: FastAPI):
    metrics.start_server_from_env()  # /metrics on METRICS_PORT (Kubernetes only)
    app.state.upstreams = Upstreams()
    app.state.limiter = RateLimiter()
    yield
    await app.state.upstreams.aclose()
    await app.state.limiter.aclose()


app = FastAPI(title="gateway", lifespan=lifespan)
metrics.install(app)  # RED metrics for every request (step 2.1)


# ── plumbing ────────────────────────────────────────────────────────────────

def get_upstreams(request: Request) -> Upstreams:
    return request.app.state.upstreams


def get_limiter(request: Request) -> RateLimiter:
    return request.app.state.limiter


@app.middleware("http")
async def request_id_and_access_log(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - started) * 1000
    response.headers["X-Request-ID"] = request_id
    if request.url.path.startswith("/api"):
        log.info("rid=%s %s %s -> %s in %.1f ms", request_id, request.method, request.url.path, response.status_code, elapsed_ms)
    return response


@app.exception_handler(UpstreamUnreachable)
async def upstream_unreachable(request: Request, exc: UpstreamUnreachable) -> JSONResponse:
    log.error("rid=%s %s", request.state.request_id, exc)
    return JSONResponse(status_code=502, content={"detail": f"{exc.service} unreachable"})


@app.exception_handler(UpstreamTimeout)
async def upstream_timeout(request: Request, exc: UpstreamTimeout) -> JSONResponse:
    log.error("rid=%s %s", request.state.request_id, exc)
    return JSONResponse(status_code=504, content={"detail": f"{exc.service} timed out"})


async def rate_limit(
    request: Request,
    x_user_id: str | None = Header(default=None),
    limiter: RateLimiter = Depends(get_limiter),
) -> None:
    # Bucket per user if known, otherwise per IP address.
    client = f"user:{x_user_id}" if x_user_id and USER_ID.match(x_user_id) else f"ip:{request.client.host}"
    decision = await limiter.check(client)
    request.state.ratelimit = decision
    if not decision.allowed:
        raise HTTPException(
            status_code=429,
            detail="rate limit exceeded",
            headers={
                "Retry-After": str(decision.retry_after_seconds),
                "X-RateLimit-Limit": str(decision.limit),
                "X-RateLimit-Remaining": "0",
            },
        )


def current_user(x_user_id: str | None = Header(default=None)) -> str:
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="X-User-Id header required")
    if not USER_ID.match(x_user_id):
        raise HTTPException(status_code=400, detail="invalid X-User-Id")
    return x_user_id


async def proxy(request: Request, upstreams: Upstreams, service: str, method: str, path: str, with_body: bool = False) -> Response:
    headers = {"X-Request-ID": request.state.request_id}
    content = None
    if with_body:
        content = await request.body()
        headers["Content-Type"] = request.headers.get("content-type", "application/json")
    upstream = await upstreams.forward(service, method, path, params=request.query_params, content=content, headers=headers)
    response = Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
    )
    decision: Decision | None = getattr(request.state, "ratelimit", None)
    if decision is not None and decision.remaining is not None:
        response.headers["X-RateLimit-Limit"] = str(decision.limit)
        response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
    return response


# ── public API ──────────────────────────────────────────────────────────────

api = APIRouter(prefix="/api", dependencies=[Depends(rate_limit)])


@api.get("/products")
async def list_products(request: Request, up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "catalog", "GET", "/products")


@api.get("/products/{product_id}")
async def get_product(product_id: str, request: Request, up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "catalog", "GET", f"/products/{product_id}")


@api.get("/categories")
async def categories(request: Request, up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "catalog", "GET", "/categories")


@api.get("/cart")
async def get_cart(request: Request, user: str = Depends(current_user), up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "cart", "GET", f"/carts/{user}")


@api.post("/cart/items")
async def add_to_cart(request: Request, user: str = Depends(current_user), up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "cart", "POST", f"/carts/{user}/items", with_body=True)


@api.put("/cart/items/{product_id}")
async def set_quantity(product_id: str, request: Request, user: str = Depends(current_user), up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "cart", "PUT", f"/carts/{user}/items/{product_id}", with_body=True)


@api.delete("/cart/items/{product_id}")
async def remove_from_cart(product_id: str, request: Request, user: str = Depends(current_user), up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "cart", "DELETE", f"/carts/{user}/items/{product_id}")


@api.delete("/cart")
async def clear_cart(request: Request, user: str = Depends(current_user), up: Upstreams = Depends(get_upstreams)) -> Response:
    return await proxy(request, up, "cart", "DELETE", f"/carts/{user}")


app.include_router(api)


# ── ops endpoints ───────────────────────────────────────────────────────────

@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict:
    # The gateway can always accept traffic: if an upstream is down it answers 502/504 itself,
    # and if Redis is down the limiter fails open. Making readiness depend on upstreams would
    # pull EVERY gateway pod out of service when one upstream breaks: a total outage.
    return {"status": "ready"}


@app.get("/status")
async def status(request: Request, up: Upstreams = Depends(get_upstreams), limiter: RateLimiter = Depends(get_limiter)) -> dict:
    """A human-friendly overview of every dependency (informational: always HTTP 200)."""
    result: dict[str, str] = {}
    for service in ("catalog", "cart"):
        try:
            r = await up.forward(service, "GET", "/ready")
            result[service] = "ready" if r.status_code == 200 else f"not ready (HTTP {r.status_code})"
        except (UpstreamUnreachable, UpstreamTimeout) as exc:
            result[service] = str(exc)
    try:
        await limiter.ping()
        result["rate_limiter_redis"] = "ok"
    except Exception as exc:  # noqa: BLE001 - informational endpoint
        result["rate_limiter_redis"] = f"unreachable ({type(exc).__name__})"
    return result
