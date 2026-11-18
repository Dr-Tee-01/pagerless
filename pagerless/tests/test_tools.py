"""Agent tool tests (step 4.2). Offline tests use fake HTTP; live tests need the kind cluster."""

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest

from pagerless.llm import ToolCall
from pagerless.tools import k8s, observe
from pagerless.tools.kube import KubeAPI, KubeError
from pagerless.tools.registry import MAX_RESULT_CHARS, SPECS, Toolbox


def ago(seconds: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def fake_kube(routes: dict, seen: list | None = None) -> KubeAPI:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        for prefix, body in routes.items():
            if request.url.path == prefix:
                return httpx2.Response(200, json=body)
        return httpx2.Response(403, json={"message": f"forbidden: {request.url.path}"})

    return KubeAPI("https://k8s.test", "token", transport=httpx2.MockTransport(handler))


# ---- Kubernetes tools ----------------------------------------------------------------------------

def test_events_hide_chaos_mesh_objects_twice():
    """Chaos Mesh writes events about its experiment objects into shop: they ARE the answer key."""
    events = {"items": [
        {"involvedObject": {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "PodChaos", "name": "sb-1"},
         "reason": "Applied", "message": "applied to shop/cart-x", "lastTimestamp": ago(30), "metadata": {}},
        {"involvedObject": {"apiVersion": "v1", "kind": "Pod", "name": "cart-x"}, "type": "Normal",
         "reason": "Killing", "message": "Stopping container cart", "lastTimestamp": ago(29), "metadata": {}},
        {"involvedObject": {"apiVersion": "v1", "kind": "Pod", "name": "catalog-y"}, "type": "Normal",
         "reason": "Pulled", "message": "old", "lastTimestamp": ago(4000), "metadata": {}},
    ]}
    seen = []
    out = k8s.get_events(fake_kube({"/api/v1/namespaces/shop/events": events}, seen), minutes=30)
    assert [e["reason"] for e in out["events"]] == ["Killing"]               # chaos dropped, old dropped
    assert parse_qs(urlparse(str(seen[0].url)).query)["fieldSelector"] == ["involvedObject.apiVersion!=chaos-mesh.org/v1alpha1"]


def test_pods_summarise_the_last_crash():
    pod = {"metadata": {"name": "catalog-a-1", "creationTimestamp": ago(300), "ownerReferences": [{"name": "catalog-a"}]},
           "spec": {"nodeName": "w1", "containers": [{"image": "pagerless/catalog:0.9.1",
                                                      "resources": {"limits": {"memory": "192Mi"}}}]},
           "status": {"phase": "Running", "containerStatuses": [{
               "ready": False, "restartCount": 2, "state": {"waiting": {"reason": "CrashLoopBackOff"}},
               "lastState": {"terminated": {"reason": "OOMKilled", "exitCode": 137, "finishedAt": ago(20)}}}]}}
    out = k8s.get_pods(fake_kube({"/api/v1/namespaces/shop/pods": {"items": [pod]}}), "catalog")
    p = out["pods"][0]
    assert (p["owner"], p["image"], p["ready"], p["restarts"], p["reason"]) == \
        ("catalog-a", "pagerless/catalog:0.9.1", False, 2, "CrashLoopBackOff")
    assert p["last_termination"]["reason"] == "OOMKilled" and p["last_termination"]["exit_code"] == 137
    assert len(json.dumps(out)) < 600                                        # a summary, not the raw ~8 KB object


def test_deploy_history_is_newest_first_and_marks_current():
    def rs(rev, image, cause):
        return {"metadata": {"name": f"catalog-{rev}", "creationTimestamp": ago(100 * rev),
                             "annotations": {k8s.REVISION: str(rev), k8s.CHANGE_CAUSE: cause},
                             "ownerReferences": [{"name": "catalog"}]},
                "spec": {"replicas": 0, "template": {"spec": {"containers": [{"image": image}]}}}, "status": {}}
    dep = {"metadata": {"annotations": {k8s.REVISION: "7"}}, "spec": {"replicas": 2},
           "status": {"updatedReplicas": 2, "availableReplicas": 2,
                      "conditions": [{"type": "Progressing", "status": "True", "reason": "NewReplicaSetAvailable",
                                      "lastUpdateTime": ago(60)}]}}
    api = fake_kube({"/apis/apps/v1/namespaces/shop/deployments/catalog": dep,
                     "/apis/apps/v1/namespaces/shop/replicasets": {"items": [rs(5, "c:0.9", "release 0.9"),
                                                                            rs(7, "c:0.9.2", "release 0.9.2")]}})
    out = k8s.get_deploy_history(api, "catalog")
    assert [(r["revision"], r["current"]) for r in out["releases"]] == [(7, True), (5, False)]
    assert out["conditions"]["Progressing"] == "True (NewReplicaSetAvailable)"
    # the reused ReplicaSet is 700 s old, but the rollout changed 60 s ago (journal 018)
    assert out["releases"][0]["first_created_s_ago"] >= 699 and 59 <= out["rollout"]["last_change_s_ago"] <= 62
    assert (out["rollout"]["previous_image"], out["rollout"]["previous_revision"]) == ("c:0.9", 5)
    assert out["rollout"]["last_change_kind"].startswith("NEW IMAGE")


def test_a_restart_with_the_same_image_is_not_called_a_release():
    rs = lambda rev: {"metadata": {"name": f"catalog-{rev}", "creationTimestamp": ago(100),
                                   "annotations": {k8s.REVISION: str(rev)}, "ownerReferences": [{"name": "catalog"}]},
                      "spec": {"replicas": 0, "template": {"spec": {"containers": [{"image": "c:0.10"}]}}}, "status": {}}
    dep = {"metadata": {"annotations": {k8s.REVISION: "8"}},
           "spec": {"replicas": 2, "template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": "now"}}}},
           "status": {"conditions": []}}
    api = fake_kube({"/apis/apps/v1/namespaces/shop/deployments/catalog": dep,
                     "/apis/apps/v1/namespaces/shop/replicasets": {"items": [rs(7), rs(8)]}})
    kind = k8s.get_deploy_history(api, "catalog")["rollout"]["last_change_kind"]
    assert kind.startswith("SAME IMAGE") and "rollout restart" in kind


def test_unknown_service_is_refused_before_any_request():
    seen = []
    with pytest.raises(ValueError, match="unknown service"):
        k8s.get_pods(fake_kube({}, seen), "kube-system")
    assert seen == []


# ---- metrics and logs ----------------------------------------------------------------------------

def test_metric_series_about_chaos_or_other_namespaces_are_dropped():
    assert observe._keep({"namespace": "shop", "pod": "catalog-1"})
    assert observe._keep({"app": "gateway"})                                 # no namespace label: fine
    assert not observe._keep({"namespace": "chaos", "pod": "chaos-daemon-x"})
    assert not observe._keep({"namespace": "observability"})
    assert not observe._keep({"pod": "chaos-daemon-lcw88"})                   # `max by (pod)` dropped the namespace


def prom(body):
    return httpx2.MockTransport(lambda r: httpx2.Response(200, json=body))


def test_query_metrics_refuses_chaos_and_cleans_values():
    with pytest.raises(observe.ObserveError):
        observe.query_metrics('up{namespace="chaos"}')
    body = {"status": "success", "data": {"resultType": "vector", "result": [
        {"metric": {"app": "catalog", "instance": "10.0.0.1:9102"}, "value": [0, "0.123456"]},
        {"metric": {"app": "cart"}, "value": [0, "NaN"]},
        {"metric": {"pod": "chaos-daemon-1"}, "value": [0, "9"]}]}}
    out = observe.query_metrics("rate(x[1m])", transport=prom(body))
    assert out["series"] == [{"labels": {"app": "catalog"}, "value": 0.1235}, {"labels": {"app": "cart"}, "value": None}]


def test_query_metrics_reports_promql_errors_for_the_model_to_fix():
    t = httpx2.MockTransport(lambda r: httpx2.Response(400, json={"status": "error", "errorType": "bad_data",
                                                                    "error": "parse error"}))
    with pytest.raises(observe.ObserveError, match="bad_data: parse error"):
        observe.query_metrics("rate(", transport=t)


def test_search_logs_scopes_to_shop_and_escapes_the_filter():
    seen = []

    def handler(request):
        seen.append(parse_qs(urlparse(str(request.url)).query)["query"][0])
        if request.url.path.endswith("/query_range"):
            return httpx2.Response(200, json={"data": {"result": [{"stream": {"pod": "catalog-1"}, "values": [
                ["1", json.dumps({"ts": "t1", "level": "ERROR", "msg": "Exception in ASGI application\n",
                                  "exception": "Traceback...\nRuntimeError: pricing rule not found for product"})]]}]}})
        return httpx2.Response(200, json={"data": {"result": [{"metric": {"msg": "GET /products -> 500"}, "value": [0, "41"]}]}})

    out = observe.search_logs("catalog", contains='say "hi"', level="error", transport=httpx2.MockTransport(handler))
    assert seen[0] == '{namespace="shop", app="catalog", level="ERROR"} |= "say \\"hi\\""'
    assert out["lines"][0]["exception"] == "RuntimeError: pricing rule not found for product"
    assert out["most_common_messages"] == [{"msg": "GET /products -> 500", "count": 41}]
    with pytest.raises(observe.ObserveError):
        observe.search_logs("chaos-daemon")


# ---- the registry --------------------------------------------------------------------------------

def test_specs_are_read_only_and_never_generic():
    names = {s.name for s in SPECS}
    # Adding a tool means reviewing it for leaks (concept 19); 7.1 added the two trace tools (journal 027).
    assert names == {"get_pods", "get_deploy_history", "get_events", "query_metrics", "search_logs",
                     "get_traces", "get_service_graph", "search_knowledge"}      # 7.2: knowledge base (reviewed)
    assert not any(w in n for n in names for w in ("exec", "kubectl", "delete", "patch", "apply", "scale", "secret"))


def test_toolbox_turns_errors_into_data_and_caps_size(monkeypatch):
    box = Toolbox(fake_kube({}))
    assert "unknown tool" in box.run(ToolCall("1", "delete_pod", {}))["error"]
    assert "bad arguments" in box.run(ToolCall("2", "get_pods", {"svc": "cart"}))["error"]
    assert "unknown service" in box.run(ToolCall("3", "get_pods", {"service": "etcd"}))["error"]
    assert "403" in box.run(ToolCall("4", "get_pods", {"service": "cart"}))["error"]     # forbidden → data
    monkeypatch.setattr(k8s, "get_pods", lambda api, service: {"service": "cart", "pods": ["x" * 10] * 2000})
    big = box.run(ToolCall("5", "get_pods", {"service": "cart"}))
    assert len(json.dumps(big)) <= MAX_RESULT_CHARS + 200                    # small "shrunk" note on top
    assert big["service"] == "cart" and 0 < len(big["pods"]) < 2000          # still valid, still useful
    assert big["shrunk"]["dropped_items"]["pods"] == 2000 - len(big["pods"])


# ---- live: each tool returns correct data in isolation (the step's "done when") ---------------------

def cluster_up() -> bool:
    return bool(shutil.which("kubectl")) and subprocess.run(
        ["kubectl", "--context", "kind-pagerless", "get", "sa", "pagerless-agent", "-n", "pagerless"],
        capture_output=True).returncode == 0


live = pytest.mark.skipif(not cluster_up(), reason="needs the kind cluster with k8s/pagerless applied")


@pytest.fixture(scope="module")
def box():
    return Toolbox.for_agent()


@live
def test_live_every_tool_returns_data(box):
    pods = box.run(ToolCall("1", "get_pods", {"service": "catalog"}))
    assert pods["pods"] and all(p["image"].startswith("pagerless/catalog:") for p in pods["pods"])
    hist = box.run(ToolCall("2", "get_deploy_history", {"service": "catalog"}))
    assert sum(r["current"] for r in hist["releases"]) == 1
    assert box.run(ToolCall("3", "get_deploy_history", {"service": "mongo"}))["kind"] == "StatefulSet"
    assert "events" in box.run(ToolCall("4", "get_events", {"minutes": 60}))
    m = box.run(ToolCall("5", "query_metrics", {"promql": 'sum by (app) (rate(http_requests_total{namespace="shop"}[1m]))'}))
    assert {s["labels"]["app"] for s in m["series"]} >= {"gateway", "catalog"}
    logs = box.run(ToolCall("6", "search_logs", {"service": "gateway", "minutes": 5}))
    assert logs["lines"] and "error" not in logs


@live
def test_live_the_agent_identity_is_really_read_only(box):
    for path in ("/api/v1/namespaces/shop/secrets", "/apis/chaos-mesh.org/v1alpha1/namespaces/shop/podchaos",
                 "/api/v1/namespaces/chaos/pods", "/api/v1/namespaces"):
        with pytest.raises(KubeError) as info:
            box.api.get(path)
        assert info.value.status == 403, path


def test_ages_are_also_given_in_words():
    assert k8s.human(65450) == "18h 10m ago" and k8s.human(108) == "1m ago" and k8s.human(42) == "42s ago"
    assert k8s.human(200000) == "2d 7h ago" and k8s.human(None) is None
