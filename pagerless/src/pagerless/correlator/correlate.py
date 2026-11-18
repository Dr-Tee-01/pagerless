"""The correlator (step 6.4): many alerts → few incidents, each with ranked suspects.

Grouping, with a Redis sliding window:
  - The open incident's alerts live in a Redis SORTED SET (score = alert time): ordered by time, and
    "everything since t" / "drop everything before t" are single commands (ZRANGEBYSCORE / ZREMRANGEBYSCORE).
  - An alert joins the open incident if it arrives within `quiet_s` (5 min) of the incident's LAST alert;
    otherwise the incident is closed and a new one opens. Incidents expire from Redis after a day.
  - Redis (not a Python dict) because the correlator must survive restarts and, later, run as several
    copies that share state; every update is a few atomic commands.

Ranking suspects (rank()):
  evidence[s]   distinct things seen on s (one per detector × signal/pattern), + 2 for every finding
                whose text names s ("connecting to redis")
  victim rule   if something s depends on also has evidence, s is probably a VICTIM: ×0.3
  depth bonus   further down the call chain = more likely the origin (problems flow upward): ×(1 + 0.25·depth)
The ranking is a hint for the agent (Phase 7) and for humans, not a verdict.
"""

from __future__ import annotations

import json
import os
import uuid
from collections import defaultdict
from dataclasses import dataclass, field

import redis

from pagerless.correlator.alerts import Alert
from pagerless.correlator.topology import dependencies, depth

QUIET_S = 300.0
TTL_S = 86400


@dataclass
class Incident:
    id: int
    alerts: list[Alert]
    suspects: list[tuple[str, float]] = field(default_factory=list)

    @property
    def start(self) -> float:
        return min(a.t for a in self.alerts)

    @property
    def end(self) -> float:
        return max(a.t for a in self.alerts)


def rank(alerts: list[Alert]) -> list[tuple[str, float]]:
    evidence: dict[str, float] = defaultdict(float)
    seen = set()
    for a in alerts:
        key = (a.source, a.service, a.what.split(" ")[0] if a.source != "logs" else a.what.split(": ", 1)[-1])
        if key not in seen:
            seen.add(key)
            evidence[a.service] += 1
        for m in a.mentions:
            evidence[m] += 2
    scored = {}
    for s, e in evidence.items():
        victim = any(evidence.get(d, 0) > 0 for d in dependencies(s))
        scored[s] = e * (0.3 if victim else 1.0) * (1 + 0.25 * depth(s))
    return sorted(scored.items(), key=lambda kv: -kv[1])


class Correlator:
    def __init__(self, url: str | None = None, namespace: str | None = None, quiet_s: float = QUIET_S) -> None:
        self.r = redis.Redis.from_url(url or os.getenv("CORRELATOR_REDIS_URL", "redis://localhost:6379/2"),
                                      socket_timeout=2, decode_responses=True)
        self.p = f"pagerless:corr:{namespace or uuid.uuid4().hex[:8]}:"
        self.quiet_s = quiet_s

    def ingest(self, alert: Alert) -> int:
        """Add one alert (alerts must arrive in time order); returns the incident id it joined."""
        open_id, last = self.r.mget(self.p + "open", self.p + "last_t")
        if open_id is None or alert.t - float(last) > self.quiet_s:
            open_id = self.r.incr(self.p + "next_id")
            self.r.rpush(self.p + "incidents", open_id)
            self.r.expire(self.p + "incidents", TTL_S)
        key = f"{self.p}incident:{open_id}"
        pipe = self.r.pipeline()                                    # one round trip, applied atomically
        pipe.zadd(key, {json.dumps(alert.to_dict(), sort_keys=True): alert.t})
        pipe.expire(key, TTL_S)
        pipe.set(self.p + "open", open_id, ex=TTL_S)
        pipe.set(self.p + "last_t", alert.t, ex=TTL_S)
        pipe.execute()
        return int(open_id)

    def recent(self, incident_id: int, since: float) -> list[Alert]:
        """The sliding window: an incident's alerts since `since` (ZRANGEBYSCORE)."""
        return [Alert(**json.loads(m)) for m in self.r.zrangebyscore(f"{self.p}incident:{incident_id}", since, "+inf")]

    def incidents(self) -> list[Incident]:
        out = []
        for iid in self.r.lrange(self.p + "incidents", 0, -1):
            alerts = [Alert(**json.loads(m)) for m in self.r.zrange(f"{self.p}incident:{iid}", 0, -1)]
            if alerts:
                out.append(Incident(int(iid), alerts, rank(alerts)))
        return out

    def clear(self) -> None:
        keys = list(self.r.scan_iter(self.p + "*"))
        if keys:
            self.r.delete(*keys)
