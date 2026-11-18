"""Publish an investigation's events live (step 7.3), with Redis pub/sub.

  publisher (the agent)  ── PUBLISH pagerless:live <json> ──►  subscribers (the UI server, any number)
                         └─ RPUSH pagerless:live:history (last 300) ── so a page opened late can catch up

Pub/sub is fire-and-forget: a message reaches whoever is subscribed AT THAT MOMENT and is not stored
(unlike Kafka). That's right for a live view; the history list covers late joiners.
Local compose Redis, db 3 (never the shop's Redis).
"""

import json
import os

import redis

CHANNEL, HISTORY, KEEP = "pagerless:live", "pagerless:live:history", 300


def url() -> str:
    return os.getenv("LIVE_REDIS_URL", "redis://localhost:6379/3")


class Publisher:
    def __init__(self) -> None:
        self.r = redis.Redis.from_url(url(), socket_timeout=1)

    def __call__(self, event: dict) -> None:
        msg = json.dumps(event, default=str)
        if event.get("kind") == "started":
            self.r.delete(HISTORY)                               # a new investigation starts a new story
        pipe = self.r.pipeline()
        pipe.rpush(HISTORY, msg)
        pipe.ltrim(HISTORY, -KEEP, -1)
        pipe.publish(CHANNEL, msg)
        pipe.execute()
