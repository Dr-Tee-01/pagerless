"""    uv run python -m pagerless.remediate scale catalog 3 [--dry-run]
    uv run python -m pagerless.remediate restart cart
    uv run python -m pagerless.remediate rollback catalog [--to-revision N]
    uv run python -m pagerless.remediate drain pagerless-worker   /   uncordon pagerless-worker
    uv run python -m pagerless.remediate verify        # every fence, as the remediator, all dry runs

Real (not dry-run) actions are appended to pagerless/reports/actions.jsonl (git-ignored): the audit trail.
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
    a = p.parse_args()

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
