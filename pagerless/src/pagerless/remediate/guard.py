"""Guardrails around the remediator (step 8.2, ADR-0033): who may act, when, how often, how much at once.

    request(action, target, args, mode)  →  outcome: done | pending | observed | refused
        1. kill switch on?                         → refused + escalated
        2. plan it (a server-side dry run, 8.1)    → the fences refuse? refused + escalated
        3. risk rules: may this action run "auto", or does it need a human ("approve")?
        4. mode observe  → record the proposal, never act
           mode approve, or the action needs approval → pending (+ escalated), a human runs `approve <id>`
           mode auto and allowed → 5.
        5. budget: ≤ 3 real actions per rolling hour, ≤ 1 per target per 10 min (Lua, atomic)
           lock:   one remediation at a time (SET NX PX; released only by its owner, Lua)
           act, release the lock                   → done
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
from pagerless.tools.kube import KubeError

MODES = ("observe", "approve", "auto")
P = "pagerless:guard:"
PAUSED, LOCK, BUDGET, PENDING, ESCALATIONS = P + "paused", P + "lock", P + "actions", P + "pending:", P + "escalations"
MAX_PER_HOUR, TARGET_COOLDOWN_S, LOCK_TTL_MS, PENDING_TTL_S = 3, 600, 5 * 60 * 1000, 30 * 60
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
    outcome: str = ""                       # done | pending | observed | refused
    needs: str = "auto"                     # what the risk rules require: auto | approve | never
    reasons: list[str] = field(default_factory=list)
    plan: dict = field(default_factory=dict)
    result: dict = field(default_factory=dict)
    why: str = ""                           # who/what asked (the alert or incident), for the audit trail
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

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
                 notify: Callable[[dict], None] | None = None, clock: Callable[[], float] = time.time):
        self.rem = remediator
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
                why: str = "") -> Decision:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        d = Decision(uuid.uuid4().hex[:8], action, target, dict(args or {}), mode, why=why)
        if (paused := self.r.get(PAUSED)) is not None:
            return self._refuse(d, f"remediation is paused (kill switch: {paused})")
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
            res = self._call(d.action, d.target, d.args, dry_run=False)
            d.result, d.outcome = res.to_dict(), "done"
        except (Refused, KubeError, TimeoutError) as e:
            return self._refuse(d, f"the action failed: {e}")
        finally:
            self._unlock(keys=[LOCK], args=[d.id])
        return self._record(d)

    def _call(self, action: str, target: str, args: dict, dry_run: bool) -> Result:
        if action not in ("rollback", "restart", "scale", "drain", "uncordon"):
            raise Refused(f"{action!r} is not an action I have")
        return getattr(self.rem, action)(target, **args, dry_run=dry_run)

    def _refuse(self, d: Decision, reason: str) -> Decision:
        d.outcome = "refused"
        d.reasons.append(reason)
        return self._record(d, escalate=True)

    def _record(self, d: Decision, escalate: bool = False) -> Decision:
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
        return d
