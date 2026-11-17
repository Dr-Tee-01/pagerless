import re
import shutil
import subprocess

import pytest

from runner import prom
from runner.scenarios import NS, SCENARIOS

FAULT_TYPES = {"pod_crash", "network_latency", "network_partition", "cpu_saturation"}
SERVICES = {"gateway", "cart", "catalog"}


def seconds(duration: str) -> int:
    return int(re.fullmatch(r"(\d+)s", duration).group(1))


@pytest.mark.parametrize("scenario", SCENARIOS.values(), ids=list(SCENARIOS))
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
    for s in SCENARIOS.values():
        name = s.manifest("c" * 32)["metadata"]["name"]
        assert s.name not in name and s.fault_type.split("_")[0] not in name


def cluster_available() -> bool:
    if not shutil.which("kubectl"):
        return False
    return subprocess.run(["kubectl", "get", "crd", "networkchaos.chaos-mesh.org"], capture_output=True).returncode == 0


@pytest.mark.skipif(not cluster_available(), reason="needs the kind cluster with Chaos Mesh")
@pytest.mark.parametrize("scenario", SCENARIOS.values(), ids=list(SCENARIOS))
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
