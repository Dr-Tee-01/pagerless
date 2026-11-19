"""Guardrails around the remediator (step 8.2, ADR-0033): who may act, when, how often, how much at once.

    request(action, target, args, mode)  →  outcome: done | reverted | failed | pending | observed | refused
        1. kill switch on?                         → refused + escalated
        2. plan it (a server-side dry run, 8.1)    → the fences refuse? refused + escalated
        3. risk rules: may this action run "auto", or does it need a human ("approve")?
        4. mode observe  → record the proposal, never act
           mode approve, or the action needs approval → pending (+ escalated), a human runs `approve <id>`
           mode auto and allowed → 5.
        5. budget: ≤ 3 real actions per rolling hour, ≤ 1 per target per 10 min (Lua, atomic)
           lock:   one remediation at a time (SET NX PX; released only by its owner, Lua)
           health before → act → wait 60 s → health after (step 8.3)
           worse, or the rollout never finished → undo it (same lock)  → reverted
           (can't be undone, e.g. a restart)                            → failed, a human must act
           release the lock                                             → done
    Every decision is logged (reports/guard.jsonl) and refusals/pending go to the escalation list and the
    live page.

Why a lock AND a budget? The lock stops two actions overlapping (two agent processes, a retry); the
budget stops a confused agent from acting again and again (a loop that "fixes" by restarting forever).
The cooldown also leaves time to check whether the last action helped (step 8.3).

State lives in the LOCAL compose Redis, db 4 (never the shop's Redis). Tests use db 12.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import redis

from pagerless.remediate.actions import Refused, Remediator, Result
from pagerless.remediate.health import compare, snapshot
from pagerless.tools.kube import KubeError

MODES = ("observe", "approve", "auto")
P = "pagerless:guard:"
PAUSED, LOCK, BUDGET, PENDING, ESCALATIONS = P + "paused", P + "lock", P + "actions", P + "pending:", P + "escalations"
INFLIGHT = P + "inflight"   # an action that started but wasn't verified yet; survives a dying process (journal 032)
MAX_PER_HOUR, TARGET_COOLDOWN_S, LOCK_TTL_MS, PENDING_TTL_S = 3, 600, 10 * 60 * 1000, 30 * 60
ENDINGS = ("done", "reverted", "failed")   # outcomes that end an incident's remediation (step 8.4)
SETTLE_S = 60        # step 8.3: wait this long after an action, then judge the next 60 s of health
AUDIT = Path(__file__).resolve().parents[3] / "reports" / "guard.jsonl"

# Atomic budget check-and-reserve. KEYS[1] = the sorted set (score = time, member = "<id>|<target>").
# Without Lua, two processes could both count "2 < 3" and both act: read-then-write must be one step.
BUDGET_LUA = """
local now, hour, cooldown, max, target, member = tonumber(ARGV[1]), 3600, tonumber(ARGV[2]), tonumber(ARGV[3]), ARGV[4], ARGV[5]
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - hour)
if redis.call('ZCARD', KEYS[1]) >= max then return 'budget' end
for _, m in ipairs(redis.call('ZRANGEBYSCORE', KEYS[1], now - cooldown, '+inf')) do
  if string.sub(m, -(#target + 1)) == '|' .. target then return 'cooldown' end
end
redis.call('ZADD', KEYS[1], now, member)
redis.call('EXPIRE', KEYS[1], hour)
return 'ok'
"""
# Release the lock only if we still own it (it may have expired and been taken by someone else).
UNLOCK_LUA = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) else return 0 end"


def url() -> str:
    return os.getenv("GUARD_REDIS_URL", "redis://localhost:6379/4")


@dataclass
class Decision:
    id: str
    action: str
    target: str
    args: dict
    mode: str
    outcome: str = ""                       # done | reverted | failed | pending | observed | refused | escalated | resolved
    needs: str = "auto"                     # what the risk rules require: auto | approve | never
    reasons: list[str] = field(default_factory=list)
    plan: dict = field(default_factory=dict)
    result: dict = field(default_factory=dict)
    why: str = ""                           # who/what asked (the alert or incident), for the audit trail
    ref: str = ""                           # the investigation report this came from (step 8.4: postmortems)
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    ended: str = ""                         # when this decision reached its current outcome

    def to_dict(self) -> dict:
        return asdict(self)


def risk(action: str, plan: Result, args: dict) -> tuple[str, list[str]]:
    """How much autonomy this action may have. Rule of thumb: adding capacity may be automatic, taking
    it away (or touching many things at once) needs a human."""
    b = plan.before
    if action == "scale":
        if int(args["replicas"]) < b.get("replicas", 0):
            return "approve", ["scaling DOWN removes capacity"]
        return "auto", ["scaling up adds capacity"]
    if action == "restart":
        if b.get("replicas", 0) < 2:
            return "approve", [f"only {b.get('replicas')} replica: users see a gap while it restarts"]
        return "auto", ["rolling restart, other replicas keep serving"]
    if action == "rollback":
        if any(n.startswith("⛔") for n in plan.notes):
            return "never", ["the target image was already rolled back from: it would redeploy the problem"]
        warn = [n for n in plan.notes if n.startswith("⚠️")]
        if warn:
            return "approve", ["the rollback target may be a release that was already rolled back"]
        if any("SAME image" in n for n in plan.notes):
            return "approve", ["the target has the same image: not a real rollback"]
        return "auto", ["back to the previous image"]
    if action == "drain":
        return "approve", ["a drain moves many pods and touches a node"]
    if action == "uncordon":
        return "auto", ["only allows scheduling again"]
    return "approve", [f"no rule for {action!r}"]


class Guard:
    def __init__(self, remediator: Remediator | None, r: redis.Redis | None = None, audit: Path | None = AUDIT,
                 notify: Callable[[dict], None] | None = None, clock: Callable[[], float] = time.time,
                 verify: bool = True, health: Callable[[], dict] | None = None, settle_s: float = SETTLE_S,
                 sleep: Callable[[float], None] = time.sleep, on_end: Callable[[dict], None] | None = None):
        self.rem = remediator
        self.on_end = on_end
        self.verify, self.health, self.settle_s, self.sleep = verify, health or snapshot, settle_s, sleep
        self.r = r or redis.Redis.from_url(url(), socket_timeout=2, decode_responses=True)
        self.audit, self.notify, self.clock = audit, notify, clock
        self._budget, self._unlock = self.r.register_script(BUDGET_LUA), self.r.register_script(UNLOCK_LUA)

    # ---------- the kill switch ----------
    def pause(self, why: str = "") -> None:
        self.r.set(PAUSED, why or "paused")

    def resume(self) -> None:
        self.r.delete(PAUSED)

    # ---------- the main entry ----------
    def request(self, action: str, target: str, args: dict | None = None, mode: str = "approve",
                why: str = "", ref: str = "") -> Decision:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        d = Decision(uuid.uuid4().hex[:8], action, target, dict(args or {}), mode, why=why, ref=ref)
        if (paused := self.r.get(PAUSED)) is not None:
            return self._refuse(d, f"remediation is paused (kill switch: {paused})")
        if (stale := self.unverified()) is not None:
            return self._refuse(d, f"an earlier action was never verified: [{stale['id']}] {stale['action']} "
                                   f"{stale['target']} at {stale['at']} (its process died?). Check {stale['target']}, "
                                   "then: python -m pagerless.remediate resolve")
        try:
            plan = self._call(action, target, d.args, dry_run=True)
        except (Refused, KubeError, TypeError) as e:
            return self._refuse(d, f"the plan was refused: {e}")
        d.plan = plan.to_dict()
        d.needs, d.reasons = risk(action, plan, d.args)
        if d.needs == "never":                                       # unsafe in every mode: not even for approval
            return self._refuse(d, "unsafe: refused in every mode (a human can still act with the operator CLI)")
        if mode == "observe":
            d.outcome = "observed"
            return self._record(d)
        if mode == "approve" or d.needs == "approve":
            self.r.set(PENDING + d.id, json.dumps(d.to_dict()), ex=PENDING_TTL_S)
            d.outcome = "pending"
            d.reasons.append(f"waiting for a human: python -m pagerless.remediate approve {d.id}")
            return self._record(d, escalate=True)
        return self._execute(d)

    def approve(self, decision_id: str, by: str = "human") -> Decision:
        raw = self.r.get(PENDING + decision_id)
        if raw is None:
            raise KeyError(f"no pending action {decision_id} (expired after {PENDING_TTL_S // 60} min, or done)")
        self.r.delete(PENDING + decision_id)
        d = Decision(**json.loads(raw))
        d.reasons.append(f"approved by {by}")
        if (paused := self.r.get(PAUSED)) is not None:              # approval doesn't bypass the kill switch
            return self._refuse(d, f"remediation is paused (kill switch: {paused})")
        if (stale := self.unverified()) is not None:
            return self._refuse(d, f"an earlier action was never verified: [{stale['id']}] {stale['action']} "
                                   f"{stale['target']} at {stale['at']}. Check it, then: python -m pagerless.remediate resolve")
        try:                                                          # the world may have changed: plan again
            plan = self._call(d.action, d.target, d.args, dry_run=True)
        except (Refused, KubeError) as e:
            return self._refuse(d, f"the plan was refused on approval: {e}")
        if plan.before != d.plan.get("before"):
            d.reasons.append("note: the target changed since the request (re-planned)")
        d.plan = plan.to_dict()
        return self._execute(d)

    def deny(self, decision_id: str, by: str = "human") -> Decision:
        raw = self.r.get(PENDING + decision_id)
        if raw is None:
            raise KeyError(f"no pending action {decision_id}")
        self.r.delete(PENDING + decision_id)
        d = Decision(**json.loads(raw))
        d.outcome = "refused"
        d.reasons.append(f"denied by {by}")
        return self._record(d)

    def escalate(self, target: str, reason: str, why: str = "", ref: str = "") -> Decision:
        """No automatic action fits (step 8.3 playbook): tell a human, change nothing."""
        d = Decision(uuid.uuid4().hex[:8], "none", target, {}, "observe", outcome="escalated", needs="human",
                     reasons=[reason], why=why, ref=ref)
        return self._record(d, escalate=True)

    def pending(self) -> list[dict]:
        return [json.loads(v) for k in self.r.scan_iter(PENDING + "*") if (v := self.r.get(k))]

    # ---------- internals ----------
    def _execute(self, d: Decision) -> Decision:
        # Lock FIRST: a request that loses the race must not use up a budget slot.
        if not self.r.set(LOCK, d.id, nx=True, px=LOCK_TTL_MS):
            return self._refuse(d, f"another remediation is in progress ({self.r.get(LOCK)})")
        try:
            verdict = self._budget(keys=[BUDGET], args=[self.clock(), TARGET_COOLDOWN_S, MAX_PER_HOUR, d.target,
                                                         f"{d.id}|{d.target}"])
            if verdict == "budget":
                return self._refuse(d, f"action budget used up: {MAX_PER_HOUR} actions in the last hour; "
                                       "a human should look")
            if verdict == "cooldown":
                return self._refuse(d, f"{d.target} was changed less than {TARGET_COOLDOWN_S // 60} min ago: "
                                       "wait to see whether that helped")
            before = self._health(d) if self.verify else None
            # Write down "acting now" BEFORE acting, in Redis: if this process dies between the change and its
            # verification, the next request sees it and refuses until a human has looked (journal 032).
            self.r.set(INFLIGHT, json.dumps({"id": d.id, "action": d.action, "target": d.target, "args": d.args,
                                             "plan": d.plan, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}))
            try:
                res = self._call(d.action, d.target, d.args, dry_run=False)
            except TimeoutError as e:                              # e.g. new pods never became Ready
                d.reasons.append(f"the action did not finish: {e}")
                return self._revert(d, d.plan, "the change never finished rolling out")
            d.result, d.outcome = res.to_dict(), "done"
            if self.verify:
                self.sleep(self.settle_s)                          # let the change take effect...
                after = self._health(d)                            # ...then measure only the new state
                verdict, why = compare(before, after)
                d.result["verify"] = {"before": before, "after": after, "verdict": verdict, "why": why}
                if verdict == "worse":
                    return self._revert(d, d.result, "; ".join(why))
                d.reasons.append("verified: " + "; ".join(why))
        except (Refused, KubeError) as e:
            return self._refuse(d, f"the action failed: {e}")
        finally:
            self._finish(d)
        return self._record(d)

    def _finish(self, d: Decision) -> None:
        raw = self.r.get(INFLIGHT)
        if raw and json.loads(raw).get("id") == d.id:                 # verified (or reverted/failed + escalated)
            self.r.delete(INFLIGHT)
        self._unlock(keys=[LOCK], args=[d.id])

    def unverified(self) -> dict | None:
        """An in-flight record whose owner no longer holds the lock = a process that died mid-action."""
        raw = self.r.get(INFLIGHT)
        if raw is None:
            return None
        rec = json.loads(raw)
        return None if self.r.get(LOCK) == rec["id"] else rec      # still running in another process: not stale

    def resolve(self, by: str = "human") -> dict | None:
        """A human checked the target after a dead process: clear the record so actions may run again."""
        rec = self.unverified()
        if rec:
            self.r.delete(INFLIGHT)
            self._record(Decision(rec["id"], rec["action"], rec["target"], rec["args"], "approve", outcome="resolved",
                                  reasons=[f"unverified action resolved by {by}"]))
        return rec

    def _health(self, d: Decision) -> dict:
        snap = dict(self.health())
        if d.action in ("rollback", "restart", "scale"):
            snap.update(self.rem.target_ready(d.target))
        return snap

    def _revert(self, d: Decision, done: dict, why: str) -> Decision:
        """Step 8.3: undo inside the same lock. Not counted against the budget: it restores, it doesn't add."""
        try:
            undo = self.rem.undo(done)
        except (Refused, KubeError, TimeoutError) as e:
            d.outcome = "failed"
            d.reasons.append(f"WORSE ({why}) and the undo failed: {e}. A human must act now")
            return self._record(d, escalate=True)
        if undo is None:
            d.outcome = "failed"
            d.reasons.append(f"WORSE ({why}) and a {d.action} can't be undone. A human must act now")
            return self._record(d, escalate=True)
        d.outcome = "reverted"
        d.result["undo"] = undo.to_dict()
        d.reasons.append(f"WORSE after the action ({why}): undone automatically")
        return self._record(d, escalate=True)

    def _call(self, action: str, target: str, args: dict, dry_run: bool) -> Result:
        if action not in ("rollback", "restart", "scale", "drain", "uncordon"):
            raise Refused(f"{action!r} is not an action I have")
        return getattr(self.rem, action)(target, **args, dry_run=dry_run)

    def _refuse(self, d: Decision, reason: str) -> Decision:
        d.outcome = "refused"
        d.reasons.append(reason)
        return self._record(d, escalate=True)

    def _record(self, d: Decision, escalate: bool = False) -> Decision:
        d.ended = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rec = d.to_dict()
        if escalate:
            self.r.lpush(ESCALATIONS, json.dumps(rec))
            self.r.ltrim(ESCALATIONS, 0, 199)
        if self.audit:
            self.audit.parent.mkdir(exist_ok=True)
            with self.audit.open("a") as f:
                f.write(json.dumps(rec) + "\n")
        if self.notify:
            try:
                self.notify({"kind": "guard", "t": time.time(), "escalated": escalate, **rec})
            except Exception:  # noqa: BLE001 - a broken notifier must never change a decision
                pass
        if self.on_end and d.outcome in ENDINGS:                     # step 8.4: an incident ended → postmortem
            try:
                self.on_end(rec)
            except Exception as e:  # noqa: BLE001 - writing a postmortem must never change a decision
                print(f"   ⚠️ postmortem not written: {type(e).__name__}: {e}")
        return d
