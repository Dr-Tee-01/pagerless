"""Guardrails (step 8.2): modes, risk rules, kill switch, budget, cooldown, lock. Local Redis db 12, no cluster."""

import threading
import time

import pytest
import redis

from pagerless.remediate.actions import Refused, Result
from pagerless.remediate.guard import LOCK, MAX_PER_HOUR, Guard

URL = "redis://localhost:6379/12"


class FakeRemediator:
    """Records real (non-dry-run) calls; dry runs return a plan."""

    def __init__(self, replicas=2, warn=False, slow=0.0):
        self.calls, self.replicas, self.warn, self.slow = [], replicas, warn, slow

    def _res(self, action, target, dry_run, notes=()):
        if not dry_run:
            time.sleep(self.slow)
            self.calls.append((action, target))
        return Result(action, target, dry_run, done=not dry_run, before={"replicas": self.replicas}, notes=list(notes))

    def scale(self, target, replicas, dry_run=False):
        if not 1 <= replicas <= 4:
            raise Refused("outside 1..4")
        return self._res("scale", target, dry_run)

    def restart(self, target, dry_run=False):
        if target == "mongo":
            raise Refused("'mongo' is not a shop Deployment I may change")
        return self._res("restart", target, dry_run)

    def rollback(self, target, to_revision=None, dry_run=False):
        return self._res("rollback", target, dry_run, ["⚠️ was active before"] if self.warn else ["plan: 3 → 2"])

    def drain(self, target, dry_run=False):
        return self._res("drain", target, dry_run)


@pytest.fixture
def r():
    c = redis.Redis.from_url(URL, decode_responses=True)
    try:
        c.ping()
    except redis.ConnectionError:
        pytest.skip("needs the local compose Redis (docker compose up -d redis)")
    c.flushdb()
    yield c
    c.flushdb()


def guard(r, rem=None, **kw):
    events = []
    return Guard(rem or FakeRemediator(), r=r, audit=None, notify=events.append, **kw), events


def test_auto_runs_safe_actions_and_escalates_risky_ones(r):
    g, events = guard(r)
    assert g.request("scale", "catalog", {"replicas": 3}, mode="auto").outcome == "done"
    d = g.request("scale", "cart", {"replicas": 1}, mode="auto")             # scaling DOWN
    assert (d.outcome, d.needs) == ("pending", "approve")
    assert g.request("drain", "pagerless-worker", mode="auto").outcome == "pending"
    assert g.rem.calls == [("scale", "catalog")]
    assert [e["outcome"] for e in events if e["escalated"]] == ["pending", "pending"]
    assert g.approve(d.id).outcome == "done"
    assert g.rem.calls[-1] == ("scale", "cart")
    with pytest.raises(KeyError):
        g.approve(d.id)                                                      # one approval, one action


def test_single_replica_restart_and_warned_rollback_need_a_human(r):
    g, _ = guard(r, FakeRemediator(replicas=1, warn=True))
    assert g.request("restart", "orders", mode="auto").needs == "approve"
    assert g.request("rollback", "catalog", mode="auto").needs == "approve"
    assert g.rem.calls == []


def test_observe_never_acts_and_deny_drops(r):
    g, _ = guard(r)
    assert g.request("restart", "cart", mode="observe").outcome == "observed"
    d = g.request("restart", "cart", mode="approve")
    assert g.deny(d.id).outcome == "refused"
    assert g.rem.calls == [] and g.pending() == []


def test_kill_switch_refuses_everything_including_approvals(r):
    g, _ = guard(r)
    d = g.request("drain", "pagerless-worker", mode="auto")
    g.pause("incident review")
    assert g.request("scale", "catalog", {"replicas": 3}, mode="auto").outcome == "refused"
    a = g.approve(d.id)
    assert a.outcome == "refused" and "paused" in a.reasons[-1]
    g.resume()
    assert g.request("scale", "catalog", {"replicas": 3}, mode="auto").outcome == "done"


def test_fence_refusals_are_escalated(r):
    g, events = guard(r)
    d = g.request("restart", "mongo", mode="auto")
    assert d.outcome == "refused" and "not a shop Deployment" in d.reasons[-1]
    assert g.request("scale", "catalog", {"replicas": 9}, mode="auto").outcome == "refused"
    assert g.request("delete", "catalog", mode="auto").outcome == "refused"     # not an action at all
    assert sum(e["escalated"] for e in events) == 3 and g.rem.calls == []


def test_budget_and_cooldown(r):
    now = [1_000_000.0]
    g, _ = guard(r, clock=lambda: now[0])
    assert g.request("restart", "cart", mode="auto").outcome == "done"
    d = g.request("restart", "cart", mode="auto")                               # same target, 0 min later
    assert d.outcome == "refused" and "less than 10 min" in d.reasons[-1]
    now[0] += 601                                                               # cooldown over
    for target in ("gateway", "catalog"):
        assert g.request("restart", target, mode="auto").outcome == "done"
    d = g.request("restart", "cart", mode="auto")                               # 4th in the hour
    assert d.outcome == "refused" and "budget" in d.reasons[-1]
    assert len(g.rem.calls) == MAX_PER_HOUR
    now[0] += 3600                                                              # an hour later: budget back
    assert g.request("restart", "cart", mode="auto").outcome == "done"


def test_one_action_at_a_time_and_the_lock_is_released(r):
    rem = FakeRemediator(slow=0.5)
    g1, _ = guard(r, rem)
    g2, _ = guard(r, rem)                                                       # a second agent process
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("a", g1.request("restart", "cart", mode="auto")))
    t.start()
    time.sleep(0.1)
    b = g2.request("restart", "gateway", mode="auto")
    t.join()
    assert out["a"].outcome == "done"
    assert b.outcome == "refused" and "in progress" in b.reasons[-1]
    assert r.get(LOCK) is None                                                  # released by its owner
    assert g2.request("restart", "gateway", mode="auto").outcome == "done"      # loser didn't burn budget


def test_unlock_only_by_the_owner(r):
    g, _ = guard(r)
    r.set(LOCK, "someone-else", px=60_000)
    g._unlock(keys=[LOCK], args=["me"])
    assert r.get(LOCK) == "someone-else"


class RememberingRemediator(FakeRemediator):
    def rollback(self, target, to_revision=None, dry_run=False):
        return self._res("rollback", target, dry_run, ["⛔ pagerless rolled back FROM pagerless/catalog:0.10.2 at …"])


def test_rollback_to_an_image_we_left_is_refused_in_every_mode(r):
    g, events = guard(r, RememberingRemediator())
    for mode in ("observe", "approve", "auto"):
        d = g.request("rollback", "catalog", mode=mode)
        assert (d.outcome, d.needs) == ("refused", "never")
    assert g.pending() == [] and g.rem.calls == [] and all(e["escalated"] for e in events)
