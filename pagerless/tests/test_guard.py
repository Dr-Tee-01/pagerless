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
    kw.setdefault("verify", False)                               # step 8.3 verification has its own tests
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



# ---------- step 8.3: verify after acting, undo if worse ----------
class VerifyingRemediator(FakeRemediator):
    def __init__(self, stuck=False, **kw):
        super().__init__(**kw)
        self.stuck, self.undone = stuck, []

    def rollback(self, target, to_revision=None, dry_run=False):
        if not dry_run:
            self.calls.append(("rollback", target))
            if self.stuck:
                raise TimeoutError("catalog not rolled out after 120s")
        return Result("rollback", target, dry_run, done=not dry_run, before={"revision": "35", "replicas": 2},
                      notes=["plan: 35 → 34"])

    def target_ready(self, name):
        return {"target": name, "want": 2, "ready": 2, "target_ready": True}

    def undo(self, done):
        self.undone.append((done["action"], done["before"]))
        return Result("rollback", done["target"], False, done=True)


def health_seq(*snaps):
    it = iter(snaps)
    return lambda: dict(next(it))


def test_a_fix_that_makes_things_worse_is_undone(r):
    rem = VerifyingRemediator()
    g, events = guard(r, rem, verify=True, settle_s=0, sleep=lambda s: None,
                      health=health_seq({"error_ratio": 0.0, "p95_s": 0.02}, {"error_ratio": 0.19, "p95_s": 0.03}))
    d = g.request("rollback", "catalog", mode="auto")
    assert d.outcome == "reverted" and "0.0% → 19.0%" in d.reasons[-1]
    assert rem.undone == [("rollback", {"revision": "35", "replicas": 2})]      # back to what was there
    assert events[-1]["escalated"] and r.get(LOCK) is None


def test_a_fix_that_helps_stays(r):
    rem = VerifyingRemediator()
    g, _ = guard(r, rem, verify=True, settle_s=0, sleep=lambda s: None,
                 health=health_seq({"error_ratio": 0.2, "p95_s": 0.03}, {"error_ratio": 0.0, "p95_s": 0.02}))
    d = g.request("rollback", "catalog", mode="auto")
    assert d.outcome == "done" and rem.undone == [] and d.result["verify"]["verdict"] == "ok"


def test_a_stuck_rollout_is_undone_from_the_plan(r):
    rem = VerifyingRemediator(stuck=True)
    g, _ = guard(r, rem, verify=True, settle_s=0, sleep=lambda s: None,
                 health=health_seq({"error_ratio": 0.0, "p95_s": 0.02}))
    d = g.request("rollback", "catalog", mode="auto")
    assert d.outcome == "reverted" and rem.undone[0][1]["revision"] == "35"


def test_a_worse_restart_cant_be_undone_and_is_escalated(r):
    rem = VerifyingRemediator()
    rem.undo = lambda done: None
    g, events = guard(r, rem, verify=True, settle_s=0, sleep=lambda s: None,
                      health=health_seq({"error_ratio": 0.0, "p95_s": 0.02}, {"error_ratio": 0.0, "p95_s": 2.5}))
    d = g.request("restart", "cart", mode="auto")
    assert d.outcome == "failed" and "can't be undone" in d.reasons[-1] and events[-1]["escalated"]


def test_compare_needs_a_real_change():
    from pagerless.remediate.health import compare
    assert compare({"error_ratio": 0.001}, {"error_ratio": 0.003})[0] == "ok"       # tripled, but tiny
    assert compare({"error_ratio": 0.0}, {"error_ratio": 0.05})[0] == "worse"
    assert compare({"p95_s": 0.02}, {"p95_s": 0.2})[0] == "ok"                       # 10×, still fast
    assert compare({"p95_s": 0.02}, {"p95_s": 1.2})[0] == "worse"
    assert compare({}, {"target_ready": False, "target": "catalog", "ready": 1, "want": 2})[0] == "worse"


# ---------- step 8.3: the playbook and the closed loop ----------
def test_playbook_maps_diagnoses_to_safe_actions_only():
    from pagerless.remediate.playbook import propose
    rep = lambda f, s, c=0.9: {"fault_type": f, "root_cause_service": s, "confidence": c}
    assert (propose(rep("bad_deploy", "catalog")).action, propose(rep("bad_deploy", "catalog")).target) == ("rollback", "catalog")
    p = propose(rep("cpu_saturation", "gateway"), current_replicas=2)
    assert (p.action, p.args) == ("scale", {"replicas": 3})
    assert propose(rep("cpu_saturation", "gateway"), current_replicas=4).action is None       # at the cap
    for f, s in (("network_partition", "cart"), ("network_latency", "catalog"), ("pod_crash", "cart"),
                 ("bad_deploy", "redis"), ("bad_deploy", "mongo")):
        assert propose(rep(f, s)).action is None
    assert propose(rep("bad_deploy", "catalog", c=0.5)).action is None                         # unsure → human


def test_closed_loop_escalates_when_no_action_fits(r):
    from pagerless.remediate.closed_loop import act_on

    class Api:
        def get(self, path):
            return {"spec": {"replicas": 2}}

    rem = FakeRemediator()
    rem.api = Api()
    g, events = guard(r, rem)
    d = act_on({"fault_type": "network_partition", "root_cause_service": "cart", "confidence": 0.9}, "5xx", "auto", guard=g)
    assert d.outcome == "escalated" and rem.calls == [] and events[-1]["escalated"]
    d = act_on({"fault_type": "bad_deploy", "root_cause_service": "catalog", "confidence": 0.9}, "5xx", "auto", guard=g)
    assert d.outcome == "done" and rem.calls == [("rollback", "catalog")]


def test_an_action_whose_process_died_blocks_new_ones_until_resolved(r):
    import json as _json
    from pagerless.remediate.guard import INFLIGHT
    # what a process leaves behind if it dies between acting and verifying (journal 032)
    r.set(INFLIGHT, _json.dumps({"id": "dead0001", "action": "rollback", "target": "catalog", "args": {},
                                 "plan": {}, "at": "2026-11-18T21:54:14+00:00"}))
    g, events = guard(r)
    d = g.request("scale", "gateway", {"replicas": 3}, mode="auto")
    assert d.outcome == "refused" and "never verified" in d.reasons[-1] and events[-1]["escalated"]
    assert g.resolve()["id"] == "dead0001" and g.resolve() is None
    assert g.request("scale", "gateway", {"replicas": 3}, mode="auto").outcome == "done"
    assert r.get(INFLIGHT) is None                                       # cleared after a normal action


def test_a_running_action_in_another_process_is_not_stale(r):
    import json as _json
    from pagerless.remediate.guard import INFLIGHT
    r.set(INFLIGHT, _json.dumps({"id": "live0001", "action": "restart", "target": "cart", "args": {}, "plan": {}, "at": "x"}))
    r.set(LOCK, "live0001", px=60_000)
    g, _ = guard(r)
    assert g.unverified() is None
