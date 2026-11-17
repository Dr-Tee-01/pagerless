"""Token-bucket rate limiting, stored in Redis.

The token bucket, in plain words: every client has a bucket that holds up to CAPACITY tokens.
Each request takes one token. Tokens drip back in at REFILL_PER_SEC. An empty bucket means
"429 Too Many Requests, retry after N seconds".
  - CAPACITY allows short bursts (a page load firing 10 requests at once is fine)
  - REFILL_PER_SEC sets the long-run average rate

Why Redis and not a Python dict: with several gateway copies (pods), each would have its own
dict and a client could get CAPACITY x copies. Redis is one shared bucket for all copies.
Why a Lua script: "read tokens, refill, take one, save" must be ONE atomic step, otherwise
concurrent requests race (the same lesson as the cart stock bug in journal 005).
The script uses Redis's own clock (TIME), so gateway copies with skewed clocks agree.
"""

import logging
import math
import os
from dataclasses import dataclass

import redis.asyncio as redis
from prometheus_client import Counter
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError, RedisError, TimeoutError

log = logging.getLogger("gateway.ratelimit")

# Every decision the limiter makes (step 2.1). outcome: allowed / limited / fail_open
DECISIONS = Counter("ratelimit_decisions_total", "Rate-limiter decisions", ["outcome"])

TOKEN_BUCKET = """
local capacity = tonumber(ARGV[1])
local rate     = tonumber(ARGV[2])
local t   = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local saved  = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(saved[1]) or capacity
local ts     = tonumber(saved[2]) or now
tokens = math.min(capacity, tokens + (now - ts) * rate)
local allowed, retry_after = 0, 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  retry_after = (1 - tokens) / rate
end
redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', KEYS[1], math.ceil(capacity / rate) + 60)
return {allowed, tostring(tokens), tostring(retry_after)}
"""


@dataclass
class Decision:
    allowed: bool
    limit: int
    remaining: int | None  # None = limiter unavailable (fail-open)
    retry_after_seconds: int = 0


class RateLimiter:
    def __init__(self, url: str | None = None, capacity: int | None = None, refill_per_sec: float | None = None) -> None:
        self.capacity = capacity if capacity is not None else int(os.getenv("RATE_LIMIT_CAPACITY", "20"))
        self.refill_per_sec = refill_per_sec if refill_per_sec is not None else float(os.getenv("RATE_LIMIT_REFILL_PER_SEC", "10"))
        self._redis = redis.from_url(
            url or os.getenv("REDIS_URL", "redis://localhost:6379/1"),  # db 1: separate from carts (db 0)
            decode_responses=True,
            # The limiter sits in front of EVERY request, so it must never be slow:
            # tiny timeouts and one quick retry (enough to survive a Redis restart, see journal 005).
            socket_timeout=0.25,
            socket_connect_timeout=0.25,
            retry=Retry(NoBackoff(), retries=1),
            retry_on_error=[ConnectionError, TimeoutError],
        )

    async def check(self, client_id: str) -> Decision:
        try:
            allowed, tokens, retry_after = await self._redis.eval(
                TOKEN_BUCKET, 1, f"ratelimit:{client_id}", self.capacity, self.refill_per_sec
            )
        except RedisError as exc:
            # FAIL-OPEN: if the limiter itself is broken, let traffic through rather than
            # taking the whole shop down. (ADR-0008 explains the trade-off.)
            log.warning("rate limiter unavailable, allowing request (fail-open)", extra={"error": f"{type(exc).__name__}: {exc}"})
            DECISIONS.labels("fail_open").inc()
            return Decision(allowed=True, limit=self.capacity, remaining=None)
        DECISIONS.labels("allowed" if int(allowed) else "limited").inc()
        return Decision(
            allowed=bool(int(allowed)),
            limit=self.capacity,
            remaining=math.floor(float(tokens)),
            retry_after_seconds=math.ceil(float(retry_after)),
        )

    async def ping(self) -> bool:
        return await self._redis.ping()

    async def aclose(self) -> None:
        await self._redis.aclose()
