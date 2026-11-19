"""Diagnosis → playbook → guard → act → verify → keep or undo (step 8.3): the whole loop.

    python -m pagerless.agent --remediate observe|approve|auto "<alert>"

The investigation itself runs as the read-only agent identity (the LLM only ever sees read tools). Only
after the report exists does this module mint the remediator's token, and only for the playbook's
proposal, through the guard. No action proposed → the reason is escalated to a human.
"""

from __future__ import annotations

from typing import Callable

from pagerless.remediate.actions import DEPLOYMENTS, Remediator
from pagerless.remediate.guard import Decision, Guard
from pagerless.remediate.playbook import propose


def act_on(report: dict, alert: str, mode: str, notify: Callable[[dict], None] | None = None,
           guard: Guard | None = None, ref: str = "", on_end: Callable[[dict], None] | None = None) -> Decision:
    g = guard or Guard(Remediator.as_remediator(), notify=notify, on_end=on_end)
    svc = report.get("root_cause_service")
    replicas = None
    if svc in DEPLOYMENTS:
        replicas = g.rem.api.get(f"/apis/apps/v1/namespaces/shop/deployments/{svc}")["spec"].get("replicas")
    p = propose(report, replicas)
    why = f"{alert} → diagnosis {report.get('fault_type')}/{svc} (confidence {report.get('confidence')})"
    if p.action is None:
        return g.escalate(svc or "?", p.reason, why=why, ref=ref)
    return g.request(p.action, p.target, p.args, mode=mode, why=why + f"; playbook: {p.reason}", ref=ref)
