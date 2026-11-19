"""From a diagnosis to a proposed action (step 8.3, ADR-0034): plain code, not the LLM.

The LLM decides WHAT is wrong (fault_type, root_cause_service, confidence); this table decides WHAT TO
DO about it. The model never names an action or its arguments, so a prompt injection hidden in a log
line can't talk it into "scale to 4" or "drain the node": the worst it can do is a wrong diagnosis,
and the guard + verification handle those.

    bad_deploy        → rollback <service>                 (the release is the cause: undo it)
    cpu_saturation    → scale <service> +1 (max 4)         (more pods share the load)
    pod_crash         → nothing: Kubernetes already replaced the pod
    network_* / others → nothing safe in our four actions → a human
    low confidence (< 0.7) or a service we can't change → a human
"""

from __future__ import annotations

from dataclasses import dataclass

from pagerless.remediate.actions import DEPLOYMENTS, MAX_REPLICAS

MIN_CONFIDENCE = 0.7


@dataclass
class Proposal:
    action: str | None             # None = no automatic action: escalate with `reason`
    target: str | None
    args: dict
    reason: str


def propose(report: dict, current_replicas: int | None = None) -> Proposal:
    fault, svc = report.get("fault_type"), report.get("root_cause_service")
    conf = float(report.get("confidence") or 0)
    if conf < MIN_CONFIDENCE:
        return Proposal(None, svc, {}, f"confidence {conf:.2f} < {MIN_CONFIDENCE}: a human should decide")
    if svc not in DEPLOYMENTS:
        return Proposal(None, svc, {}, f"{svc!r} isn't a Deployment I may change (databases, network): a human")
    if fault == "bad_deploy":
        return Proposal("rollback", svc, {}, "the latest release is the cause: roll it back")
    if fault == "cpu_saturation":
        if current_replicas is None or current_replicas >= MAX_REPLICAS:
            return Proposal(None, svc, {}, f"already at {current_replicas} replicas: a human should look")
        return Proposal("scale", svc, {"replicas": current_replicas + 1}, "more replicas share the CPU load")
    if fault == "pod_crash":
        return Proposal(None, svc, {}, "Kubernetes already replaced the crashed pod: nothing to do")
    return Proposal(None, svc, {}, f"no safe automatic action for {fault}: a human should look")
