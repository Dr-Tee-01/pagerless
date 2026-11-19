"""The remediator's own fence (step 8.1): refusals, rollback targets, drains that wait. No cluster needed."""

import pytest

from pagerless.remediate.actions import DEPLOYMENTS, Refused, Remediator


def rs(rev, image, history=None, uid="dep-uid"):
    ann = {"deployment.kubernetes.io/revision": str(rev)}
    if history:
        ann["deployment.kubernetes.io/revision-history"] = history
    return {"metadata": {"annotations": ann, "ownerReferences": [{"uid": uid}]},
            "spec": {"template": {"metadata": {"labels": {"app": "catalog", "pod-template-hash": f"h{rev}"}},
                                  "spec": {"containers": [{"name": "catalog", "image": image}]}}}}


def dep(rev, image, replicas=2):
    return {"metadata": {"uid": "dep-uid", "generation": 5, "annotations": {"deployment.kubernetes.io/revision": str(rev)}},
            "spec": {"replicas": replicas, "template": {"spec": {"containers": [{"name": "catalog", "image": image}]}}},
            "status": {"observedGeneration": 5, "replicas": replicas, "updatedReplicas": replicas,
                       "availableReplicas": replicas, "readyReplicas": replicas}}


def pod(name, app, owner="ReplicaSet", ready=True, phase="Running", terminating=False):
    md = {"name": name, "labels": {"app": app}, "ownerReferences": [{"kind": owner}]}
    if terminating:
        md["deletionTimestamp"] = "2026-11-18T21:00:00Z"
    return {"metadata": md, "status": {"phase": phase, "conditions": [{"type": "Ready", "status": "True" if ready else "False"}]}}


def node(name, unschedulable=False, ready=True):
    return {"metadata": {"name": name}, "spec": {"unschedulable": unschedulable},
            "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "False"}]}}


class FakeAPI:
    """GET answers come from `routes` (a value, or a list consumed one per call); writes are recorded."""

    def __init__(self, routes):
        self.routes, self.writes = routes, []

    def get(self, path, **params):
        key = (path, tuple(sorted((k, v) for k, v in params.items() if v is not None)))
        val = self.routes.get(key, self.routes.get(path))
        if val is None:
            raise AssertionError(f"unexpected GET {key}")
        return val.pop(0) if isinstance(val, list) and len(val) > 1 else (val[0] if isinstance(val, list) else val)

    def patch(self, path, body, kind="strategic", dry_run=False):
        self.writes.append(("PATCH", path, body, dry_run))
        return {}

    def post(self, path, body, dry_run=False):
        self.writes.append(("POST", path, body, dry_run))
        return {}


def rem(routes):
    return Remediator(FakeAPI(routes), wait_s=5, poll_s=0, sleep=lambda s: None)


DEP = "/apis/apps/v1/namespaces/shop/deployments/catalog"
RSS = "/apis/apps/v1/namespaces/shop/replicasets"


def test_only_shop_deployments_and_bounds():
    r = rem({DEP: dep(3, "pagerless/catalog:0.10")})
    for bad in ("mongo", "redis", "kps-grafana", "loadgen"):
        with pytest.raises(Refused):
            r.restart(bad)
    with pytest.raises(Refused, match="outside 1..4"):
        r.scale("catalog", 5)
    with pytest.raises(Refused, match="outside 1..4"):
        r.scale("catalog", 0)
    with pytest.raises(Refused, match="already has 2"):
        r.scale("catalog", 2)
    assert r.api.writes == []                                     # refused = nothing sent
    assert set(DEPLOYMENTS) == {"gateway", "cart", "catalog", "orders", "payment", "notifier"}


def test_rollback_goes_to_the_newest_earlier_revision_with_a_different_image():
    r = rem({DEP: dep(5, "pagerless/catalog:0.10.2"),
             RSS: {"items": [rs(3, "pagerless/catalog:0.10"), rs(4, "pagerless/catalog:0.10.2-same", uid="other"),
                             rs(5, "pagerless/catalog:0.10.2")]}})
    res = r.rollback("catalog", dry_run=True)
    op, path, patch, dry = r.api.writes[0]
    assert (op, path, dry) == ("PATCH", DEP, True)
    assert patch[0]["value"]["spec"]["containers"][0]["image"] == "pagerless/catalog:0.10"
    assert "pod-template-hash" not in patch[0]["value"]["metadata"]["labels"]   # the RS's label stays behind
    assert "revision 3" in patch[1]["value"]
    assert not any("⚠️" in n for n in res.notes)


def test_rollback_warns_when_the_current_version_was_active_before():
    # current 0.10 came back via a rollback (it has a revision history): "the one before" is the bad release
    r = rem({DEP: dep(31, "pagerless/catalog:0.10"),
             RSS: {"items": [rs(30, "pagerless/catalog:0.10.2"), rs(31, "pagerless/catalog:0.10", history="25,27,29")]}})
    res = r.rollback("catalog", dry_run=True)
    assert any("⚠️" in n and "rolled back FROM" in n for n in res.notes)


def test_rollback_refuses_without_a_different_image():
    r = rem({DEP: dep(2, "pagerless/catalog:0.10"),
             RSS: {"items": [rs(1, "pagerless/catalog:0.10"), rs(2, "pagerless/catalog:0.10")]}})
    with pytest.raises(Refused, match="no earlier revision"):
        r.rollback("catalog")


def test_drain_refusals():
    with pytest.raises(Refused, match="not a worker"):
        rem({}).drain("pagerless-control-plane")
    nodes = {"items": [node("pagerless-worker"), node("pagerless-worker2", unschedulable=True)]}
    r = rem({"/api/v1/nodes": nodes})
    with pytest.raises(Refused, match="no schedulable"):
        r.drain("pagerless-worker")
    assert r.api.writes == []


def test_drain_evicts_stateless_pods_one_at_a_time_and_waits_for_a_real_replacement():
    pods_on_node = {"items": [pod("catalog-a", "catalog"), pod("redis-0", "redis", owner="StatefulSet"),
                              pod("seed-x", "seed", owner="Job", phase="Succeeded")]}
    catalog_pods = [  # what `app=catalog` returns on each poll after the eviction
        {"items": [pod("catalog-a", "catalog", terminating=True), pod("catalog-b", "catalog")]},     # 1 of 2: wait
        {"items": [pod("catalog-a", "catalog", terminating=True), pod("catalog-b", "catalog"),
                   pod("catalog-c", "catalog", ready=False)]},                                       # new one not Ready
        {"items": [pod("catalog-b", "catalog"), pod("catalog-c", "catalog")]},                       # 2 Ready: done
    ]
    r = rem({"/api/v1/nodes": {"items": [node("pagerless-worker"), node("pagerless-worker2")]},
             ("/api/v1/namespaces/shop/pods", (("fieldSelector", "spec.nodeName=pagerless-worker"),)):
                 [pods_on_node, {"items": [pod("redis-0", "redis", owner="StatefulSet"),
                                           pod("catalog-a", "catalog", terminating=True)]}],
             ("/api/v1/namespaces/shop/pods", (("labelSelector", "app=catalog"),)): catalog_pods,
             DEP: dep(3, "pagerless/catalog:0.10")})
    res = r.drain("pagerless-worker")
    kinds = [(w[0], w[1].rsplit("/", 1)[-1]) for w in r.api.writes]
    assert kinds == [("PATCH", "pagerless-worker"), ("POST", "eviction")]   # cordon, then ONE eviction
    assert r.api.writes[1][1].endswith("/pods/catalog-a/eviction")
    assert catalog_pods == [{"items": [pod("catalog-b", "catalog"), pod("catalog-c", "catalog")]}]  # polled until Ready
    assert any("redis-0 stays" in n for n in res.notes)
    assert res.after["shop_pods"] == ["redis-0"]                             # terminating pods aren't "left"


def test_rollback_remembers_what_it_left_in_the_cluster_and_refuses_to_go_back():
    import json as _json
    r = rem({DEP: dep(5, "pagerless/catalog:0.10.2"),
             RSS: {"items": [rs(3, "pagerless/catalog:0.10"), rs(5, "pagerless/catalog:0.10.2")]}})
    r.rollback("catalog", dry_run=True)
    memory = _json.loads(next(op["value"] for op in r.api.writes[0][2] if "rolled-back-from" in op["path"]))
    assert list(memory) == ["pagerless/catalog:0.10.2"]                        # what we're leaving
    # later: catalog runs 0.10 again; "rollback" would pick 0.10.2, which we left
    d = dep(6, "pagerless/catalog:0.10")
    d["metadata"]["annotations"]["pagerless.dev/rolled-back-from"] = _json.dumps(memory)
    r2 = rem({DEP: d, RSS: {"items": [rs(5, "pagerless/catalog:0.10.2"), rs(6, "pagerless/catalog:0.10", history="3")]}})
    res = r2.rollback("catalog", dry_run=True)
    assert any(n.startswith("⛔") for n in res.notes)


def test_reactivation_guess_ignores_images_that_ran_again():
    from pagerless.remediate.actions import _rolled_back_from
    # 1: A, 2: B, 3: A again (re-activation → B left at 3), 4: B again (re-activation → A left at 4)
    revs = {3: rs(3, "A", history="1"), 4: rs(4, "B", history="2")}
    assert _rolled_back_from(revs) == {"A": 4}                                 # B ran again at 4: not flagged


def test_rolling_back_to_a_remembered_image_on_purpose_forgets_it():
    import json as _json
    d = dep(6, "pagerless/catalog:0.10.2")
    d["metadata"]["annotations"]["pagerless.dev/rolled-back-from"] = _json.dumps({"pagerless/catalog:0.10": "t1"})
    r = rem({DEP: d, RSS: {"items": [rs(5, "pagerless/catalog:0.10"), rs(6, "pagerless/catalog:0.10.2")]}})
    r.rollback("catalog", to_revision=5, dry_run=True)
    memory = _json.loads(next(op["value"] for op in r.api.writes[0][2] if "rolled-back-from" in op["path"]))
    assert memory == {"pagerless/catalog:0.10.2": memory["pagerless/catalog:0.10.2"]}   # 0.10 forgotten, 0.10.2 left
