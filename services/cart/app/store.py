"""Cart storage in Redis.

Each cart is two Redis HASHES (a hash = a small field -> value table under one key):
  cart:<id>:qty       product_id -> quantity              e.g.  p1 -> 2
  cart:<id>:products  product_id -> {"name", "price_cents"} (JSON snapshot from catalog)

Both keys get a TTL (time to live). Every change resets it ("sliding expiry"), so an
active cart stays alive and an abandoned one deletes itself after CART_TTL_SECONDS.
"""

import json
import os

import redis.asyncio as redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError, TimeoutError

_redis: redis.Redis | None = None


def ttl_seconds() -> int:
    # Read on every call (not once at import) so tests and demos can shorten it.
    return int(os.getenv("CART_TTL_SECONDS", "86400"))  # default: 1 day


def connect() -> None:
    global _redis
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    _redis = redis.from_url(
        url,
        decode_responses=True,        # give us str instead of bytes
        # Fail fast if Redis is unreachable, and survive a Redis RESTART (dead pooled connections):
        #  - journal 005: without retries, every Redis restart caused one 503 ("Connection closed by server")
        #  - journal 013: with 2 s timeouts x 4 attempts, a network PARTITION made cart wait ~10 s, longer
        #    than the gateway's 3 s budget for cart, so the gateway answered 504 "cart timed out" and
        #    hid the real cause (Redis). Timeouts must shrink inward (gateway 3 s > cart's whole Redis budget).
        # Now the worst case is 3 attempts x 0.5 s + backoff (0.05 + 0.1 s) ≈ 1.7 s < 3 s.
        socket_timeout=0.5,
        socket_connect_timeout=0.5,
        retry=Retry(ExponentialBackoff(cap=0.25, base=0.05), retries=2),
        retry_on_error=[ConnectionError, TimeoutError],
        health_check_interval=15,     # ping connections idle for >15 s before reusing them
    )


async def disconnect() -> None:
    if _redis is not None:
        await _redis.aclose()


def _r() -> redis.Redis:
    assert _redis is not None, "connect() was not called"
    return _redis


def _keys(cart_id: str) -> tuple[str, str]:
    return f"cart:{cart_id}:qty", f"cart:{cart_id}:products"


async def ping() -> bool:
    return await _r().ping()


# "Check stock AND add" as ONE atomic step, run inside Redis.
# Why: the first version read the quantity in Python, checked it, then added. Under 20
# simultaneous requests, two of them read "4 in cart" before either added, and the cart
# ended up with 6 of a product that had 5 in stock (a check-then-act race; journal 005).
# Redis runs a Lua script start-to-finish with nothing else in between, so this can't happen.
ADD_IF_IN_STOCK = """
local current = tonumber(redis.call('HGET', KEYS[1], ARGV[1]) or '0')
if current + tonumber(ARGV[2]) > tonumber(ARGV[3]) then
  return -1
end
local new = redis.call('HINCRBY', KEYS[1], ARGV[1], ARGV[2])
redis.call('HSET', KEYS[2], ARGV[1], ARGV[4])
redis.call('EXPIRE', KEYS[1], ARGV[5])
redis.call('EXPIRE', KEYS[2], ARGV[5])
return new
"""


async def add_item(
    cart_id: str, product_id: str, quantity: int, stock: int, name: str, price_cents: int
) -> int | None:
    """Add `quantity` atomically. Returns the new quantity, or None if it would exceed `stock`."""
    qty_key, prod_key = _keys(cart_id)
    snapshot = json.dumps({"name": name, "price_cents": price_cents})
    result = await _r().eval(
        ADD_IF_IN_STOCK, 2, qty_key, prod_key, product_id, quantity, stock, snapshot, ttl_seconds()
    )
    return None if int(result) == -1 else int(result)


async def set_quantity(cart_id: str, product_id: str, quantity: int) -> bool:
    """Returns False if the product isn't in the cart."""
    qty_key, prod_key = _keys(cart_id)
    if not await _r().hexists(qty_key, product_id):
        return False
    if quantity == 0:
        return await remove_item(cart_id, product_id)
    ttl = ttl_seconds()
    async with _r().pipeline(transaction=True) as pipe:
        pipe.hset(qty_key, product_id, quantity)
        pipe.expire(qty_key, ttl)
        pipe.expire(prod_key, ttl)
        await pipe.execute()
    return True


async def remove_item(cart_id: str, product_id: str) -> bool:
    """Returns False if the product wasn't in the cart."""
    qty_key, prod_key = _keys(cart_id)
    async with _r().pipeline(transaction=True) as pipe:
        pipe.hdel(qty_key, product_id)
        pipe.hdel(prod_key, product_id)
        removed, _ = await pipe.execute()
    # Note: when a hash's last field is removed, Redis deletes the key itself.
    return removed == 1


async def clear(cart_id: str) -> None:
    await _r().delete(*_keys(cart_id))


async def load(cart_id: str) -> tuple[dict[str, int], dict[str, dict], int | None]:
    """Returns (quantities, product snapshots, seconds until expiry or None)."""
    qty_key, prod_key = _keys(cart_id)
    async with _r().pipeline(transaction=False) as pipe:  # just batching reads into one round trip
        pipe.hgetall(qty_key)
        pipe.hgetall(prod_key)
        pipe.ttl(qty_key)  # -2 = key doesn't exist, -1 = exists without a TTL
        quantities, products, ttl = await pipe.execute()
    return (
        {pid: int(q) for pid, q in quantities.items()},
        {pid: json.loads(p) for pid, p in products.items()},
        ttl if ttl >= 0 else None,
    )
