"""Kubernetes tools for the agent (step 4.2): pods, deploy history, events. Read-only, namespace shop.

Results are SMALL summaries, not raw API objects: a raw pod is ~8 KB of JSON and every tool result
is re-sent to the model on every later call (journal 016: 173 → 337 → 408 input tokens).
"""

from datetime import datetime, timezone
from typing import Any

from pagerless.tools.kube import KubeAPI

NS = "shop"
SERVICES = ("gateway", "cart", "catalog", "mongo", "redis")
REVISION = "deployment.kubernetes.io/revision"
CHANGE_CAUSE = "kubernetes.io/change-cause"
# Chaos Mesh writes Events about its own experiment objects into the target namespace
# ("PodChaos sb-… Applied"): that's the answer key. Excluded by the API server AND filtered again here.
HIDDEN_EVENT_GROUPS = ("chaos-mesh.org",)


def _age_s(ts: str | None, now: datetime) -> int | None:
    if not ts:
        return None
    return int((now - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds())


def human(seconds: int | None) -> str | None:
    """'18h 10m ago': raw seconds (65450) were misread by a small model as 'newly deployed' (journal 019)."""
    if seconds is None:
        return None
    m, _ = divmod(max(seconds, 0), 60)
    h, m = divmod(m, 60)
    d, h = divmod(h, 24)
    if d:
        return f"{d}d {h}h ago"
    if h:
        return f"{h}h {m}m ago"
    return f"{m}m ago" if m else f"{seconds}s ago"


def _check_service(service: str) -> None:
    if service not in SERVICES:
        raise ValueError(f"unknown service {service!r}; one of {', '.join(SERVICES)}")


def _container_state(cs: dict) -> dict[str, Any]:
    state = cs.get("state", {})
    if "waiting" in state:
        return {"state": "waiting", "reason": state["waiting"].get("reason")}
    if "terminated" in state:
        return {"state": "terminated", "reason": state["terminated"].get("reason"),
                "exit_code": state["terminated"].get("exitCode")}
    return {"state": "running"}


def get_pods(api: KubeAPI, service: str) -> dict:
    """Pods of one service: version, readiness, restarts, why the last container died."""
    _check_service(service)
    now = datetime.now(timezone.utc)
    items = api.get(f"/api/v1/namespaces/{NS}/pods", labelSelector=f"app={service}")["items"]
    pods = []
    for p in sorted(items, key=lambda p: p["metadata"]["name"]):
        spec_c = p["spec"]["containers"][0]
        cs = next(iter(p.get("status", {}).get("containerStatuses") or []), {})
        last = cs.get("lastState", {}).get("terminated")
        owner = next((o["name"] for o in p["metadata"].get("ownerReferences", [])), None)
        pod = {
            "name": p["metadata"]["name"],
            "owner": owner,                                     # ReplicaSet = which release
            "image": spec_c["image"],
            "phase": p.get("status", {}).get("phase"),
            "ready": bool(cs.get("ready")),
            "restarts": cs.get("restartCount", 0),
            **_container_state(cs),
            "age_s": _age_s(p["metadata"].get("creationTimestamp"), now),
            "age": human(_age_s(p["metadata"].get("creationTimestamp"), now)),
            "node": p["spec"].get("nodeName"),
            "memory_limit": spec_c.get("resources", {}).get("limits", {}).get("memory"),
        }
        if last:
            pod["last_termination"] = {"reason": last.get("reason"), "exit_code": last.get("exitCode"),
                                       "seconds_ago": _age_s(last.get("finishedAt"), now)}
        if p["metadata"].get("deletionTimestamp"):
            pod["terminating"] = True
        pods.append(pod)
    return {"service": service, "namespace": NS, "pods": pods}


def _change_kind(d: dict, current: dict | None, previous: dict | None) -> str:
    if not current or not previous:
        return "first release"
    if current["image"] != previous["image"]:
        return f"NEW IMAGE: a release ({previous['image']} -> {current['image']})"
    restarted = d["spec"].get("template", {}).get("metadata", {}).get("annotations", {}).get("kubectl.kubernetes.io/restartedAt")
    how = f"pods restarted (kubectl rollout restart at {restarted})" if restarted else "config change"
    return f"SAME IMAGE: not a new release, {how}"


def get_deploy_history(api: KubeAPI, service: str) -> dict:
    """Releases of one service (newest first) and whether the current rollout is healthy."""
    _check_service(service)
    now = datetime.now(timezone.utc)
    if service in ("mongo", "redis"):                          # StatefulSets: no ReplicaSet history
        s = api.get(f"/apis/apps/v1/namespaces/{NS}/statefulsets/{service}")
        st = s.get("status", {})
        return {"service": service, "kind": "StatefulSet", "image": s["spec"]["template"]["spec"]["containers"][0]["image"],
                "replicas": s["spec"].get("replicas"), "ready": st.get("readyReplicas", 0),
                "current_revision": st.get("currentRevision"), "update_revision": st.get("updateRevision")}
    d = api.get(f"/apis/apps/v1/namespaces/{NS}/deployments/{service}")
    current_rev = d["metadata"].get("annotations", {}).get(REVISION)
    rss = [rs for rs in api.get(f"/apis/apps/v1/namespaces/{NS}/replicasets", labelSelector=f"app={service}")["items"]
           if any(o["name"] == service for o in rs["metadata"].get("ownerReferences", []))]
    releases = []
    for rs in sorted(rss, key=lambda r: int(r["metadata"].get("annotations", {}).get(REVISION, 0)), reverse=True)[:6]:
        ann = rs["metadata"].get("annotations", {})
        releases.append({
            "revision": int(ann.get(REVISION, 0)),
            "replicaset": rs["metadata"]["name"],
            "image": rs["spec"]["template"]["spec"]["containers"][0]["image"],
            "change_cause": ann.get(CHANGE_CAUSE),
            # When this ReplicaSet was FIRST created. Re-releasing an identical template REUSES the old
            # ReplicaSet, so this can be hours old for a release rolled out a minute ago (journal 018);
            # use rollout.last_change_s_ago for "when did the current release go out".
            "first_created_s_ago": _age_s(rs["metadata"].get("creationTimestamp"), now),
            "first_created": human(_age_s(rs["metadata"].get("creationTimestamp"), now)),
            "replicas": rs["spec"].get("replicas", 0),
            "ready": rs.get("status", {}).get("readyReplicas", 0),
            "current": ann.get(REVISION) == current_rev,
        })
    st = d.get("status", {})
    progressing = next((c for c in st.get("conditions", []) if c["type"] == "Progressing"), {})
    current = next((r for r in releases if r["current"]), None)
    previous = next((r for r in releases if current and r["revision"] < current["revision"]), None)
    rollout = {
        # lastUpdateTime of Progressing changes whenever the rollout makes progress: the best "release time".
        "last_change_s_ago": _age_s(progressing.get("lastUpdateTime"), now),
        "last_change": human(_age_s(progressing.get("lastUpdateTime"), now)),
        "current_image": current["image"] if current else None,
        "previous_image": previous["image"] if previous else None,     # what `kubectl rollout undo` goes back to
        "previous_revision": previous["revision"] if previous else None,
        # Step 7.1: the agent read a `kubectl rollout restart` (same image, new ReplicaSet) as a release.
        "last_change_kind": _change_kind(d, current, previous),
    }
    return {
        "service": service, "kind": "Deployment", "rollout": rollout,
        "desired": d["spec"].get("replicas"), "updated": st.get("updatedReplicas", 0),
        "available": st.get("availableReplicas", 0), "unavailable": st.get("unavailableReplicas", 0),
        "conditions": {c["type"]: f'{c["status"]} ({c.get("reason")})' for c in st.get("conditions", [])},
        "releases": releases,
    }


def get_events(api: KubeAPI, service: str | None = None, minutes: int = 30, limit: int = 25) -> dict:
    """Recent Kubernetes events in shop (optionally for one service), newest last."""
    if service:
        _check_service(service)
    now = datetime.now(timezone.utc)
    field = ",".join(f"involvedObject.apiVersion!={g}/v1alpha1" for g in HIDDEN_EVENT_GROUPS)
    items = api.get(f"/api/v1/namespaces/{NS}/events", fieldSelector=field)["items"]
    out = []
    for e in items:
        obj = e.get("involvedObject", {})
        if obj.get("apiVersion", "").split("/")[0] in HIDDEN_EVENT_GROUPS:
            continue                                          # second lock (see HIDDEN_EVENT_GROUPS)
        if service and not obj.get("name", "").startswith(service):
            continue
        when = e.get("lastTimestamp") or e.get("eventTime") or e["metadata"].get("creationTimestamp")
        ago = _age_s(when, now)
        if ago is None or ago > minutes * 60:
            continue
        out.append({"seconds_ago": ago, "type": e.get("type"), "reason": e.get("reason"),
                    "object": f'{obj.get("kind")}/{obj.get("name")}', "count": e.get("count", 1),
                    "message": (e.get("message") or "")[:200]})
    out.sort(key=lambda x: -x["seconds_ago"])
    return {"namespace": NS, "service": service, "minutes": minutes, "events": out[-limit:],
            "omitted": max(0, len(out) - limit)}
