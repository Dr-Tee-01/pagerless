import re
import shutil
import subprocess

import pytest

from runner import prom
from runner.scenarios import CHAOS, DEPLOYS, NS, SCENARIOS

FAULT_TYPES = {"pod_crash", "network_latency", "network_partition", "cpu_saturation", "bad_deploy"}
SERVICES = {"gateway", "cart", "catalog"}


def seconds(duration: str) -> int:
    return int(re.fullmatch(r"(\d+)s", duration).group(1))


@pytest.mark.parametrize("scenario", CHAOS.values(), ids=list(CHAOS))
def test_scenario_is_well_formed(scenario):
    assert scenario.fault_type in FAULT_TYPES
    assert scenario.root_cause_service in SERVICES
    assert scenario.spec["selector"]["namespaces"] == [NS]                    # stays inside the chaos fence
    if scenario.fault_seconds:
        assert seconds(scenario.spec["duration"]) == scenario.fault_seconds  # Chaos Mesh removes it by itself
    else:
        assert scenario.spec.get("action") == "pod-kill"                      # only instant faults lack a duration
    assert scenario.observe_seconds >= max(scenario.fault_seconds, 60)


def test_manifest_names_are_valid_and_unique_per_run():
    a = SCENARIOS["delay-catalog"].manifest("a" * 32)
    b = SCENARIOS["delay-catalog"].manifest("b" * 32)
    assert a["metadata"]["name"] != b["metadata"]["name"]
    assert len(a["metadata"]["name"]) <= 63 and re.fullmatch(r"[a-z0-9-]+", a["metadata"]["name"])
    assert a["metadata"]["labels"]["app.kubernetes.io/managed-by"] == "scenario-runner"
    # opaque: the object name must not reveal the scenario (the answer key)
    for s in CHAOS.values():
        name = s.manifest("c" * 32)["metadata"]["name"]
        assert s.name not in name and s.fault_type.split("_")[0] not in name


def cluster_available() -> bool:
    if not shutil.which("kubectl"):
        return False
    return subprocess.run(["kubectl", "get", "crd", "networkchaos.chaos-mesh.org"], capture_output=True).returncode == 0


@pytest.mark.skipif(not cluster_available(), reason="needs the kind cluster with Chaos Mesh")
@pytest.mark.parametrize("scenario", CHAOS.values(), ids=list(CHAOS))
def test_cluster_accepts_the_manifest(scenario):
    """Dry run against the real API server: Chaos Mesh's own validation checks every field."""
    from runner import k8s

    assert "(server dry run)" in k8s.apply(scenario.manifest("0" * 32), dry_run=True)


def test_steady_state_rules(monkeypatch):
    values = {prom.GATEWAY_RPS: 12.0, prom.GATEWAY_5XX: 0.0, prom.NOT_READY: 0.0}
    monkeypatch.setattr(prom, "scalar", lambda q, at=None: values[q])
    assert prom.steady_state()["ok"]
    values[prom.GATEWAY_5XX] = 1.2      # errors → not steady
    assert not prom.steady_state()["ok"]
    values[prom.GATEWAY_5XX], values[prom.NOT_READY] = 0.0, 1.0   # a pod not ready → not steady
    assert not prom.steady_state()["ok"]
    values[prom.NOT_READY], values[prom.GATEWAY_RPS] = 0.0, 0.0   # no shoppers → can't measure impact
    assert not prom.steady_state()["ok"]


# ---- bad deploys (step 3.3) -------------------------------------------------------------------

@pytest.mark.parametrize("scenario", DEPLOYS.values(), ids=list(DEPLOYS))
def test_bad_deploy_is_well_formed(scenario):
    assert scenario.fault_type == "bad_deploy" and scenario.root_cause_service in SERVICES
    assert scenario.image != scenario.good_image
    repo, tag = scenario.image.rsplit(":", 1)
    assert repo == scenario.good_image.rsplit(":", 1)[0]           # same service, different release
    assert re.fullmatch(r"\d+\.\d+\.\d+", tag)                   # neutral version number: no hint of the bug
    assert scenario.observe_seconds >= 60


def test_bad_releases_are_the_ones_k8s_up_builds():
    """Every bad image a scenario uses is built and loaded by scripts/k8s-up.sh."""
    import pathlib

    script = (pathlib.Path(__file__).parents[3] / "scripts" / "k8s-up.sh").read_text()
    built = re.search(r'BAD_RELEASES="([^"]+)"', script).group(1).split()
    tags = {r.split(":")[0] for r in built}
    assert {d.image.rsplit(":", 1)[1] for d in DEPLOYS.values()} == tags


def test_release_sets_the_image_before_annotating(monkeypatch):
    """Annotating first would relabel the GOOD release's history entry (see k8s.release)."""
    from runner import k8s

    calls = []
    monkeypatch.setattr(k8s, "kubectl", lambda *a, **kw: calls.append(a) or "")
    k8s.release("catalog", NS, "catalog", "pagerless/catalog:0.10.3")
    assert calls[0][2:4] == ("set", "image") and calls[0][-1] == "catalog=pagerless/catalog:0.10.3"
    assert calls[1][2] == "annotate" and calls[1][-1] == "kubernetes.io/change-cause=release 0.10.3"


def test_deploy_fault_refuses_to_start_from_a_bad_baseline(monkeypatch):
    from runner import k8s
    from runner.run import DeployFault

    fault = DeployFault(DEPLOYS["bad-deploy-catalog-errors"], "0" * 32)
    state = {"image": "pagerless/catalog:0.10.1", "revision": 7, "rollout_complete": True}
    monkeypatch.setattr(k8s, "deployment_state", lambda *a: state)
    with pytest.raises(RuntimeError):
        fault.check_baseline()                      # a bad release is still running
    state.update(image="pagerless/catalog:0.10", rollout_complete=False)
    with pytest.raises(RuntimeError):
        fault.check_baseline()                      # good image, but a rollout is still in progress
    state["rollout_complete"] = True
    fault.check_baseline()
    assert fault.previous_revision == 7             # what remove() will roll back to
