"""The remediator: exactly four actions on the shop, as its own identity (step 8.1, ADR-0032).

    rollback(deployment, to_revision=None)   put back an earlier revision's pod template
    restart(deployment)                      new pods, same spec (a template annotation, like kubectl)
    scale(deployment, replicas)              1..4
    drain(node)                              cordon a worker, move its stateless shop pods away
    uncordon(node)                           the undo of drain (not a fifth action: its inverse)

Three fences, each enough on its own for something, together for everything:
  1. this code:   only these functions, only named targets, bounds, refusals with reasons
  2. RBAC:        k8s/pagerless/remediator-rbac.yaml (which objects, which verbs)
  3. admission:   k8s/pagerless/remediator-policy.yaml (what a change may contain)
Every action accepts dry_run=True: the API server checks RBAC + admission + validation and stores
nothing (`?dryRun=All`), so a plan can be shown, approved (step 8.2) and only then executed.
"""

from __future__ import annotations

import copy
import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from pagerless.tools.kube import KubeAPI, KubeError

NS = "shop"
DEPLOYMENTS = ("gateway", "cart", "catalog", "orders", "payment", "notifier")
WORKERS = ("pagerless-worker", "pagerless-worker2")
MIN_REPLICAS, MAX_REPLICAS = 1, 4
SA_NAME = "pagerless-remediator"
REVISION = "deployment.kubernetes.io/revision"
HISTORY = "deployment.kubernetes.io/revision-history"
MEMORY = "pagerless.dev/rolled-back-from"     # {image: when}, written by our own rollbacks (step 8.2)


class Refused(Exception):
    """The remediator's own code says no (fence 1), with a reason a human can read."""


@dataclass
class Result:
    action: str
    target: str
    dry_run: bool
    done: bool = False
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def to_dict(self) -> dict:
        return asdict(self)


def _dep_path(name: str, sub: str = "") -> str:
    return f"/apis/apps/v1/namespaces/{NS}/deployments/{name}" + (f"/{sub}" if sub else "")


def _image(template: dict) -> str:
    return ",".join(c["image"] for c in template["spec"]["containers"])


def _memory(dep: dict) -> dict[str, str]:
    try:
        return json.loads(dep["metadata"].get("annotations", {}).get(MEMORY, "{}"))
    except ValueError:
        return {}


def _rolled_back_from(revs: dict[int, dict]) -> dict[str, int]:
    """Images that were rolled back FROM, read from the cluster alone (works for our rollbacks, the runner's
    `rollout undo` and anyone else's). A rollback RE-ACTIVATES an existing ReplicaSet and gives it a new
    revision number; its old numbers move to the revision-history annotation. So if revision r belongs to a
    ReplicaSet that already had an earlier revision, revision r re-activated it, and the image running at
    r-1 (if different) is one somebody went back from. → {image: the revision that left it}"""
    owner: dict[int, tuple[int, str]] = {}           # revision → (first revision of its RS, image)
    for cur, rs in revs.items():
        ann = rs["metadata"].get("annotations", {})
        nums = [cur] + [int(x) for x in ann.get(HISTORY, "").split(",") if x.strip()]
        for n in nums:
            owner[n] = (min(nums), _image(rs["spec"]["template"]))
    out: dict[str, int] = {}
    for r, (first, img) in owner.items():
        if r != first and (r - 1) in owner and owner[r - 1][1] != img:
            prev = owner[r - 1][1]
            out[prev] = max(out.get(prev, 0), r)
    # ...unless that image ran again later (then someone deliberately brought it back).
    # Still only a GUESS: re-releasing an old image also re-activates its ReplicaSet (journal 031).
    return {img: r for img, r in out.items() if not any(n > r and owner[n][1] == img for n in owner)}


def _alive(pod: dict) -> bool:
    """Not finished and not shutting down (a terminating pod still says phase=Running)."""
    return pod["status"].get("phase") not in ("Succeeded", "Failed") and not pod["metadata"].get("deletionTimestamp")


def _ready(pod: dict) -> bool:
    return any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", []))


class Remediator:
    def __init__(self, api: KubeAPI, wait_s: float = 120, poll_s: float = 2,
                 log: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep):
        self.api, self.wait_s, self.poll_s, self.log, self.sleep = api, wait_s, poll_s, log, sleep

    @classmethod
    def as_remediator(cls, **kw: Any) -> "Remediator":
        return cls(KubeAPI.for_service_account(SA_NAME, "15m"), **kw)

    # ---------- helpers ----------
    def _deployment(self, name: str) -> dict:
        if name not in DEPLOYMENTS:
            raise Refused(f"{name!r} is not a shop Deployment I may change (allowed: {', '.join(DEPLOYMENTS)})")
        return self.api.get(_dep_path(name))

    @staticmethod
    def _state(dep: dict) -> dict:
        st = dep.get("status", {})
        return {"revision": dep["metadata"].get("annotations", {}).get(REVISION),
                "image": _image(dep["spec"]["template"]), "replicas": dep["spec"].get("replicas"),
                "ready": st.get("readyReplicas", 0), "updated": st.get("updatedReplicas", 0)}

    def _wait_rolled_out(self, name: str) -> dict:
        """Until the Deployment controller has acted on our change and every pod is new and available."""
        deadline = time.monotonic() + self.wait_s
        while True:
            dep = self.api.get(_dep_path(name))
            st, want = dep.get("status", {}), dep["spec"].get("replicas", 1)
            if (st.get("observedGeneration", 0) >= dep["metadata"]["generation"]
                    and st.get("updatedReplicas", 0) == want and st.get("availableReplicas", 0) == want
                    and st.get("replicas", 0) == want):
                return self._state(dep)
            if time.monotonic() > deadline:
                raise TimeoutError(f"{name} not rolled out after {self.wait_s:.0f}s: {st}")
            self.sleep(self.poll_s)

    def _revisions(self, dep: dict) -> dict[int, dict]:
        uid = dep["metadata"]["uid"]
        rss = self.api.get(f"/apis/apps/v1/namespaces/{NS}/replicasets")["items"]
        return {int(rs["metadata"]["annotations"][REVISION]): rs for rs in rss
                if any(o.get("uid") == uid for o in rs["metadata"].get("ownerReferences", []))
                and REVISION in rs["metadata"].get("annotations", {})}

    # ---------- the four actions ----------
    def rollback(self, name: str, to_revision: int | None = None, dry_run: bool = False) -> Result:
        dep = self._deployment(name)
        res = Result("rollback", name, dry_run, before=self._state(dep))
        revs = self._revisions(dep)
        current = int(res.before["revision"])
        cur_image = res.before["image"]
        if to_revision is None:
            older = [r for r in sorted(revs, reverse=True) if r < current and _image(revs[r]["spec"]["template"]) != cur_image]
            if not older:
                raise Refused(f"{name}: no earlier revision with a different image to roll back to")
            to_revision = older[0]
        if to_revision not in revs or to_revision == current:
            raise Refused(f"{name}: revision {to_revision} isn't an earlier revision (have {sorted(revs)})")
        target = copy.deepcopy(revs[to_revision]["spec"]["template"])
        target.get("metadata", {}).get("labels", {}).pop("pod-template-hash", None)   # the RS's own label
        image = _image(target)
        if image == cur_image:
            res.notes.append(f"revision {to_revision} has the SAME image ({image}): this is a restart, not a rollback")
        memory = _memory(dep)
        if image in memory:
            res.notes.append(f"⛔ pagerless rolled back FROM {image} at {memory[image]}: image tags are immutable, "
                             "so going back to it would redeploy the same problem")
        guess = _rolled_back_from(revs)
        if image in guess and image not in memory:
            res.notes.append(f"⚠️ revision {guess[image]} looks like a rollback away from {image} (or a re-release "
                             "of an older image): check before approving")
        cur_rs = revs.get(current, {})
        if HISTORY in cur_rs.get("metadata", {}).get("annotations", {}):
            res.notes.append(
                f"⚠️ the current version ({cur_image}) was active before (revisions "
                f"{cur_rs['metadata']['annotations'][HISTORY]}): it may itself be the result of a rollback, and "
                f"revision {to_revision} ({image}) may be the release that was rolled back FROM. Check before approving.")
        res.notes.append(f"plan: revision {current} ({cur_image}) → revision {to_revision} ({image})")
        memory.pop(image, None)            # going TO it on purpose (operator, approval, undo): no longer "left"
        memory[cur_image] = res.at                                 # remember what we're leaving, IN the cluster
        patch = [{"op": "replace", "path": "/spec/template", "value": target},
                 {"op": "add", "path": "/metadata/annotations/kubernetes.io~1change-cause",
                  "value": f"pagerless rollback to revision {to_revision} ({image})"},
                 {"op": "add", "path": "/metadata/annotations/" + MEMORY.replace("/", "~1"),
                  "value": json.dumps(dict(list(memory.items())[-10:]))}]
        self.api.patch(_dep_path(name), patch, kind="json", dry_run=dry_run)
        if not dry_run:
            res.after, res.done = self._wait_rolled_out(name), True
        return res

    def restart(self, name: str, dry_run: bool = False) -> Result:
        dep = self._deployment(name)
        res = Result("restart", name, dry_run, before=self._state(dep))
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.api.patch(_dep_path(name), {"spec": {"template": {"metadata": {"annotations": {
            "kubectl.kubernetes.io/restartedAt": now}}}}}, dry_run=dry_run)
        res.notes.append("new pods with the same spec, rolled one by one (the Deployment's maxUnavailable)")
        if not dry_run:
            res.after, res.done = self._wait_rolled_out(name), True
        return res

    def scale(self, name: str, replicas: int, dry_run: bool = False) -> Result:
        dep = self._deployment(name)
        res = Result("scale", name, dry_run, before=self._state(dep))
        if not MIN_REPLICAS <= int(replicas) <= MAX_REPLICAS:
            raise Refused(f"{name}: {replicas} replicas is outside {MIN_REPLICAS}..{MAX_REPLICAS}")
        if int(replicas) == res.before["replicas"]:
            raise Refused(f"{name} already has {replicas} replicas")
        self.api.patch(_dep_path(name, "scale"), {"spec": {"replicas": int(replicas)}}, kind="merge", dry_run=dry_run)
        res.notes.append(f"plan: {res.before['replicas']} → {replicas} replicas")
        if not dry_run:
            res.after, res.done = self._wait_rolled_out(name), True
        return res

    def drain(self, node: str, dry_run: bool = False) -> Result:
        """Cordon a worker, then evict its STATELESS shop pods one at a time, each only after the previous
        one's Deployment is fully available again. StatefulSet pods (mongo, redis) stay: their data lives on
        this node's disk (local-path), so moving them would mean an outage until the node is back."""
        if node not in WORKERS:
            raise Refused(f"{node!r} is not a worker I may drain (allowed: {', '.join(WORKERS)})")
        nodes = {n["metadata"]["name"]: n for n in self.api.get("/api/v1/nodes")["items"]}
        others = [w for w in WORKERS if w != node and not nodes[w]["spec"].get("unschedulable")
                  and any(c["type"] == "Ready" and c["status"] == "True" for c in nodes[w]["status"]["conditions"])]
        if not others:
            raise Refused(f"draining {node} would leave no schedulable, Ready worker")
        pods = self.api.get(f"/api/v1/namespaces/{NS}/pods", fieldSelector=f"spec.nodeName={node}")["items"]
        res = Result("drain", node, dry_run, before={"unschedulable": bool(nodes[node]["spec"].get("unschedulable")),
                                                     "shop_pods": sorted(p["metadata"]["name"] for p in pods if _alive(p))})
        movable = []
        for p in pods:
            kind = next((o["kind"] for o in p["metadata"].get("ownerReferences", [])), None)
            name = p["metadata"]["name"]
            if not _alive(p):
                continue                                                  # finished Job pods / already leaving
            if kind == "ReplicaSet":
                movable.append((name, p["metadata"]["labels"].get("app")))
            else:
                res.notes.append(f"{name} stays ({kind}: local storage on this node, it can't move)")
        self.api.patch(f"/api/v1/nodes/{node}", {"spec": {"unschedulable": True}}, dry_run=dry_run)
        res.notes.append(f"cordoned {node}" + (" (dry run)" if dry_run else ""))
        for name, app in movable:
            body = {"apiVersion": "policy/v1", "kind": "Eviction", "metadata": {"name": name, "namespace": NS}}
            deadline = time.monotonic() + self.wait_s
            while True:
                try:
                    self.api.post(f"/api/v1/namespaces/{NS}/pods/{name}/eviction", body, dry_run=dry_run)
                    break
                except KubeError as e:
                    if e.status != 429 or time.monotonic() > deadline:      # 429 = a PodDisruptionBudget says wait
                        raise
                    self.sleep(self.poll_s)
            if not dry_run and app in DEPLOYMENTS:
                took = self._wait_replaced(app, name)
                res.notes.append(f"evicted {name}; a replacement was Ready after {took:.0f}s")
            else:
                res.notes.append(f"evicted {name}" + (" (dry run)" if dry_run else ""))
        if not dry_run:
            left = self.api.get(f"/api/v1/namespaces/{NS}/pods", fieldSelector=f"spec.nodeName={node}")["items"]
            res.after = {"unschedulable": True, "shop_pods": sorted(p["metadata"]["name"] for p in left if _alive(p))}
            res.done = True
        return res

    def _wait_replaced(self, app: str, evicted: str) -> float:
        """After an eviction the Deployment still says "2/2 available" for a while: the evicted pod keeps
        serving through its preStop sleep (journal 003). So wait for what we actually need: as many READY,
        not-terminating pods as the Deployment wants, none of them the evicted one."""
        t0 = time.monotonic()
        while True:
            want = self.api.get(_dep_path(app))["spec"].get("replicas", 1)
            pods = self.api.get(f"/api/v1/namespaces/{NS}/pods", labelSelector=f"app={app}")["items"]
            ready = [p for p in pods if _alive(p) and p["metadata"]["name"] != evicted and _ready(p)]
            if len(ready) >= want:
                return time.monotonic() - t0
            if time.monotonic() - t0 > self.wait_s:
                raise TimeoutError(f"no Ready replacement for {evicted} after {self.wait_s:.0f}s")
            self.sleep(self.poll_s)

    def uncordon(self, node: str, dry_run: bool = False) -> Result:
        if node not in WORKERS:
            raise Refused(f"{node!r} is not a worker I may change")
        res = Result("uncordon", node, dry_run)
        self.api.patch(f"/api/v1/nodes/{node}", {"spec": {"unschedulable": False}}, dry_run=dry_run)
        res.notes.append("new pods may be scheduled here again (running pods are NOT moved back)")
        res.done = not dry_run
        return res


    def target_ready(self, name: str) -> dict:
        """For the health check (step 8.3): are all of this Deployment's pods Ready and new?"""
        dep = self.api.get(_dep_path(name))
        st, want = dep.get("status", {}), dep["spec"].get("replicas", 1)
        ready = min(st.get("readyReplicas", 0), st.get("updatedReplicas", 0))
        return {"target": name, "want": want, "ready": ready, "target_ready": ready >= want}

    def undo(self, done: dict) -> Result | None:
        """The inverse of an action (step 8.3), from its recorded Result. None = can't be undone."""
        action, target, before = done["action"], done["target"], done.get("before", {})
        if action == "scale":
            return self.scale(target, int(before["replicas"]))
        if action == "rollback":
            return self.rollback(target, to_revision=int(before["revision"]))
        if action == "drain":
            return self.uncordon(target)
        return None                                                # restart / uncordon: nothing to go back to


ACTIONS = ("rollback", "restart", "scale", "drain")       # + uncordon, drain's undo
