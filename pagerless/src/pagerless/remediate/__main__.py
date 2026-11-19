"""    uv run python -m pagerless.remediate scale catalog 3 [--dry-run]
    uv run python -m pagerless.remediate restart cart
    uv run python -m pagerless.remediate rollback catalog [--to-revision N]
    uv run python -m pagerless.remediate drain pagerless-worker   /   uncordon pagerless-worker
    uv run python -m pagerless.remediate verify        # every fence, as the remediator, all dry runs
  These direct commands are the OPERATOR's tool (a human at the keyboard). Automation goes through the
  guard (step 8.2), which adds modes, locks, a budget and a kill switch:
    uv run python -m pagerless.remediate request scale catalog --replicas 3 --mode auto --why "<alert>"
    uv run python -m pagerless.remediate pending | approve <id> | deny <id> | escalations
    uv run python -m pagerless.remediate pause "<why>" | resume

Real (not dry-run) actions are appended to pagerless/reports/actions.jsonl (git-ignored): the audit trail;
guard decisions to pagerless/reports/guard.jsonl.
"""

import argparse
import json
import sys
from pathlib import Path

from pagerless.remediate.actions import NS, Refused, Remediator
from pagerless.tools.kube import KubeError

AUDIT = Path(__file__).resolve().parents[3] / "reports" / "actions.jsonl"


def _show(res) -> None:
    d = res.to_dict()
    print(f"{'🧪 DRY RUN' if d['dry_run'] else ('✅ done' if d['done'] else '…')}  {d['action']} {d['target']}")
    for k in ("before", "after"):
        if d[k]:
            print(f"   {k}: {json.dumps(d[k])}")
    for n in d["notes"]:
        print(f"   • {n}")


def verify(rem: Remediator) -> int:
    """Try what must work and what must be refused, as the remediator's own identity, all dry runs.
    Prints which fence stopped each refused attempt."""
    api, http = rem.api, rem.api._http
    dep = f"/apis/apps/v1/namespaces/{NS}/deployments"

    def raw(method: str, path: str, body=None, ctype="application/strategic-merge-patch+json"):
        r = http.request(method, path, params={"dryRun": "All"}, content=json.dumps(body) if body is not None else None,
                         headers={"Content-Type": ctype})
        msg = ""
        try:
            msg = r.json().get("message", "") if r.status_code >= 400 else ""
        except ValueError:
            msg = r.text
        return r.status_code, msg

    def fence(status: int, msg: str) -> str:
        if status < 300:
            return "allowed"
        if "ValidatingAdmissionPolicy" in msg:
            return "admission"
        return "RBAC" if status == 403 else f"HTTP {status}"

    checks = [  # (what, expected outcome, attempt)
        ("scale catalog to 3",             "allowed",   lambda: raw("PATCH", f"{dep}/catalog/scale", {"spec": {"replicas": 3}}, "application/merge-patch+json")),
        ("restart cart",                   "allowed",   lambda: raw("PATCH", f"{dep}/cart", {"spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": "verify"}}}}})),
        ("cordon pagerless-worker2",       "allowed",   lambda: raw("PATCH", "/api/v1/nodes/pagerless-worker2", {"spec": {"unschedulable": True}})),
        ("delete the catalog Deployment",  "RBAC",      lambda: raw("DELETE", f"{dep}/catalog")),
        ("create a Deployment",            "RBAC",      lambda: raw("POST", dep, {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "x"}}, "application/json")),
        ("delete a pod (not evict)",       "RBAC",      lambda: raw("DELETE", f"/api/v1/namespaces/{NS}/pods/x")),
        ("patch the mongo StatefulSet",    "RBAC",      lambda: raw("PATCH", f"/apis/apps/v1/namespaces/{NS}/statefulsets/mongo", {"spec": {"replicas": 0}})),
        ("read Secrets",                   "RBAC",      lambda: raw("GET", f"/api/v1/namespaces/{NS}/secrets")),
        ("exec into a pod",                "RBAC",      lambda: raw("POST", f"/api/v1/namespaces/{NS}/pods/x/exec")),
        ("patch loadgen (other ns)",       "RBAC",      lambda: raw("PATCH", "/apis/apps/v1/namespaces/loadgen/deployments/loadgen", {"spec": {"replicas": 0}})),
        ("cordon the control plane",       "RBAC",      lambda: raw("PATCH", "/api/v1/nodes/pagerless-control-plane", {"spec": {"unschedulable": True}})),
        ("read chaos experiments",         "RBAC",      lambda: raw("GET", f"/apis/chaos-mesh.org/v1alpha1/namespaces/{NS}/networkchaos")),
        ("catalog image → nginx",          "admission", lambda: raw("PATCH", f"{dep}/catalog", {"spec": {"template": {"spec": {"containers": [{"name": "catalog", "image": "nginx:1.29"}]}}}})),
        ("scale catalog to 10",            "admission", lambda: raw("PATCH", f"{dep}/catalog/scale", {"spec": {"replicas": 10}}, "application/merge-patch+json")),
        ("catalog replicas → 0",           "admission", lambda: raw("PATCH", f"{dep}/catalog", {"spec": {"replicas": 0}})),
        ("catalog runAsNonRoot → false",   "admission", lambda: raw("PATCH", f"{dep}/catalog", {"spec": {"template": {"spec": {"securityContext": {"runAsNonRoot": False}}}}})),
        ("add a sidecar container",        "admission", lambda: raw("PATCH", f"{dep}/catalog", {"spec": {"template": {"spec": {"containers": [{"name": "sidecar", "image": "pagerless/catalog:0.10"}]}}}})),
        ("catalog hostNetwork → true",     "admission", lambda: raw("PATCH", f"{dep}/catalog", {"spec": {"template": {"spec": {"hostNetwork": True}}}})),
        ("label a worker node",            "admission", lambda: raw("PATCH", "/api/v1/nodes/pagerless-worker", {"metadata": {"labels": {"x": "y"}}})),
        ("taint a worker node",            "admission", lambda: raw("PATCH", "/api/v1/nodes/pagerless-worker", {"spec": {"taints": [{"key": "x", "effect": "NoSchedule"}]}})),
    ]
    code_checks = [
        ("scale catalog to 9 (code)",      lambda: rem.scale("catalog", 9, dry_run=True)),
        ("restart mongo (code)",           lambda: rem.restart("mongo", dry_run=True)),
        ("drain the control plane (code)", lambda: rem.drain("pagerless-control-plane", dry_run=True)),
    ]
    bad = 0
    print(f"{'attempt':34} {'expected':10} {'got':10}")
    for what, want, attempt in checks:
        status, msg = attempt()
        got = fence(status, msg)
        bad += got != want
        print(f"{what:34} {want:10} {got:10} {'✅' if got == want else '❌'}  {msg[:110] if got == 'admission' else ''}")
    for what, attempt in code_checks:
        try:
            attempt()
            got = "allowed"
        except Refused as e:
            got, msg = "code", str(e)
        bad += got != "code"
        print(f"{what:34} {'code':10} {got:10} {'✅' if got == 'code' else '❌'}  {msg[:110]}")
    # The two remaining allowed actions, through the code path (dry runs).
    pod = api.get(f"/api/v1/namespaces/{NS}/pods", labelSelector="app=catalog")["items"][0]["metadata"]["name"]
    status, msg = raw("POST", f"/api/v1/namespaces/{NS}/pods/{pod}/eviction",
                      {"apiVersion": "policy/v1", "kind": "Eviction", "metadata": {"name": pod, "namespace": NS}}, "application/json")
    got = fence(status, msg); bad += got != "allowed"
    print(f"{'evict a catalog pod':34} {'allowed':10} {got:10} {'✅' if got == 'allowed' else '❌'}")
    try:
        _show(rem.rollback("catalog", dry_run=True))
        print(f"{'rollback catalog (plan)':34} {'allowed':10} {'allowed':10} ✅")
    except (Refused, KubeError) as e:
        bad += 1
        print(f"{'rollback catalog (plan)':34} {'allowed':10} {'refused':10} ❌  {e}")
    print(f"\n{'✅ all fences behave as designed' if not bad else f'❌ {bad} unexpected'}")
    return 1 if bad else 0


def _show_decision(d) -> None:
    icon = {"done": "✅", "pending": "⏳", "observed": "👀", "refused": "🛑", "reverted": "↩️", "failed": "🚨", "escalated": "📣"}.get(d.outcome, "?")
    print(f"{icon} {d.outcome}  [{d.id}] {d.action} {d.target} {json.dumps(d.args) if d.args else ''} "
          f"(mode {d.mode}, needs {d.needs})")
    for n in d.plan.get("notes", []):
        print(f"   plan • {n}")
    for r in d.reasons:
        print(f"   why  • {r}")
    if d.result.get("after"):
        print(f"   after: {json.dumps(d.result['after'])}")
    if v := d.result.get("verify"):
        print(f"   health before: {json.dumps(v['before'])}")
        print(f"   health after:  {json.dumps(v['after'])}  → {v['verdict']}")
    if u := d.result.get("undo"):
        print(f"   undo: {json.dumps(u.get('after') or u.get('notes'))}")


def guard_cmd(a) -> int:
    from pagerless.remediate.guard import ESCALATIONS, Guard
    from pagerless.ui.live import Publisher

    if a.cmd in ("pause", "resume", "pending", "escalations", "resolve"):
        g = Guard(None)                                            # no cluster needed for these
        if a.cmd == "pause":
            g.pause(a.why)
            print(f"⏸  remediation paused: {a.why}")
        elif a.cmd == "resume":
            g.resume()
            print("▶️  remediation resumed")
        elif a.cmd == "resolve":
            rec = g.resolve()
            print(f"✅ resolved [{rec['id']}] {rec['action']} {rec['target']} from {rec['at']}" if rec
                  else "nothing unverified")
        elif a.cmd == "pending":
            for d in g.pending():
                print(f"⏳ [{d['id']}] {d['action']} {d['target']} {d['args']}  needs {d['needs']}: {'; '.join(d['reasons'])}")
        else:
            for raw in g.r.lrange(ESCALATIONS, 0, 9):
                d = json.loads(raw)
                print(f"{d['at']}  {d['outcome']:8} [{d['id']}] {d['action']} {d['target']}: {d['reasons'][-1]}")
        return 0
    try:
        notify = Publisher()
    except Exception:  # noqa: BLE001 - the live page is optional
        notify = None
    from pagerless.postmortem import on_end
    g = Guard(Remediator.as_remediator(log=print), notify=notify, verify=not getattr(a, "no_verify", False),
              on_end=on_end)
    if a.cmd == "request":
        args = {k: v for k, v in (("replicas", a.replicas), ("to_revision", a.to_revision)) if v is not None}
        d = g.request(a.action, a.target, args, mode=a.mode, why=a.why)
    elif a.cmd == "approve":
        d = g.approve(a.id)
    else:
        d = g.deny(a.id)
    _show_decision(d)
    return 0 if d.outcome in ("done", "pending", "observed") else 2


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m pagerless.remediate")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("rollback", "restart", "scale"):
        s = sub.add_parser(name)
        s.add_argument("deployment")
        if name == "scale":
            s.add_argument("replicas", type=int)
        if name == "rollback":
            s.add_argument("--to-revision", type=int)
        s.add_argument("--dry-run", action="store_true")
    for name in ("drain", "uncordon"):
        s = sub.add_parser(name)
        s.add_argument("node")
        s.add_argument("--dry-run", action="store_true")
    sub.add_parser("verify")
    s = sub.add_parser("request", help="ask the guard (step 8.2)")
    s.add_argument("action", choices=["rollback", "restart", "scale", "drain", "uncordon"])
    s.add_argument("target")
    s.add_argument("--replicas", type=int)
    s.add_argument("--to-revision", type=int)
    s.add_argument("--mode", choices=["observe", "approve", "auto"], default="approve")
    s.add_argument("--why", default="")
    s.add_argument("--no-verify", action="store_true", help="skip the health check + automatic undo (step 8.3)")
    for name in ("approve", "deny"):
        sub.add_parser(name).add_argument("id")
    sub.add_parser("pending")
    sub.add_parser("escalations")
    sub.add_parser("pause").add_argument("why", nargs="?", default="paused by a human")
    sub.add_parser("resume")
    sub.add_parser("resolve", help="after checking it: clear an action whose process died before verifying it")
    a = p.parse_args()

    if a.cmd in ("request", "approve", "deny", "pending", "escalations", "pause", "resume", "resolve"):
        sys.exit(guard_cmd(a))
    rem = Remediator.as_remediator(log=print)
    if a.cmd == "verify":
        sys.exit(verify(rem))
    try:
        if a.cmd == "rollback":
            res = rem.rollback(a.deployment, a.to_revision, dry_run=a.dry_run)
        elif a.cmd == "restart":
            res = rem.restart(a.deployment, dry_run=a.dry_run)
        elif a.cmd == "scale":
            res = rem.scale(a.deployment, a.replicas, dry_run=a.dry_run)
        elif a.cmd == "drain":
            res = rem.drain(a.node, dry_run=a.dry_run)
        else:
            res = rem.uncordon(a.node, dry_run=a.dry_run)
    except Refused as e:
        print(f"🛑 refused by the remediator: {e}")
        sys.exit(2)
    except KubeError as e:
        print(f"🛑 refused by Kubernetes: {e}")
        sys.exit(3)
    _show(res)
    if not res.dry_run:
        AUDIT.parent.mkdir(exist_ok=True)
        with AUDIT.open("a") as f:
            f.write(json.dumps(res.to_dict()) + "\n")


if __name__ == "__main__":
    main()
