import re
import shutil
import subprocess

import pytest

from runner import prom
from runner.scenarios import CHAOS, DEPLOYS, NS, SCENARIOS

FAULT_TYPES = {"pod_crash", "network_latency", "network_partition", "cpu_saturation", "bad_deploy", "none"}
SERVICES = {"gateway", "cart", "catalog", "none"}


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
    """Every bad image a scenario uses is built and loaded by scripts/build-images.sh (used by k8s-up.sh)."""
    import pathlib

    script = (pathlib.Path(__file__).parents[3] / "scripts" / "build-images.sh").read_text()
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



# ---------- step 9.1: the benchmark set ----------
def test_twelve_failures_plus_red_herrings_and_negatives():
    from runner.scenarios import FAILURES, NEGATIVES
    assert len(FAILURES) == 12
    assert {s.fault_type for n, s in SCENARIOS.items() if n in FAILURES} == FAULT_TYPES - {"none"}
    herrings = [s for s in SCENARIOS.values() if s.decoy and s.fault_type != "none"]
    assert len(herrings) >= 2 and len(NEGATIVES) >= 2
    for s in SCENARIOS.values():
        if s.decoy:                                              # the decoy is never the root cause
            assert s.decoy.deployment != s.root_cause_service
            assert s.decoy.kind in ("restart", "scale") and 0 < s.decoy.lead_seconds < 15 * 60
    for s in NEGATIVES.values():
        assert (s.fault_type, s.root_cause_service) == ("none", "none")


def test_agent_vocabulary_can_express_every_answer():
    import importlib.util
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[3] / "pagerless/src/pagerless/agent/prompts.py"
    spec = importlib.util.spec_from_file_location("prompts_for_test", src)
    text = src.read_text()
    for s in SCENARIOS.values():
        assert f'"{s.fault_type}"' in text and f'"{s.root_cause_service}"' in text


def test_every_scenario_has_an_alert():
    from runner.evaluate import ALERTS, EVAL_SET
    for name in EVAL_SET:
        assert name in SCENARIOS and EVAL_SET[name] in ALERTS


def test_fingerprints_ignore_noise_but_not_failure_modes():
    from runner.repro import compare, fingerprint
    base = {"gateway_requests": 1000, "gateway_5xx": 0, "peak_p95_ms_by_service": {"gateway": 40, "catalog": 954},
            "peak_pods_not_ready": 0, "container_restarts_by_pod": {}, "oom_killed_pods": [],
            "peak_cpu_throttled_pct_by_pod": {"catalog-abc-1": 12}}
    a = fingerprint(base)
    assert a == {"errors": False, "slow": ["catalog"], "not_ready": False, "restarts": False, "oom": False, "throttled": []}
    noisy = fingerprint(base | {"gateway_5xx": 2, "peak_p95_ms_by_service": {"gateway": 55, "catalog": 1200, "orders": 900}})
    assert compare([a, noisy]) == (True, [])                                   # orders is a bystander
    other = fingerprint(base | {"gateway_5xx": 300, "peak_pods_not_ready": 2})
    assert compare([a, other]) == (False, ["errors", "not_ready"])
    # journal 034: 4.3 % vs 8.1 % errors is the same failure; a 3-second not-ready blip without impact isn't one
    quiet = base | {"peak_p95_ms_by_service": {}}
    assert compare([fingerprint(quiet | {"gateway_5xx": 43}), fingerprint(quiet | {"gateway_5xx": 81})]) == (True, [])
    assert compare([fingerprint(quiet), fingerprint(quiet | {"peak_pods_not_ready": 1})]) == (True, [])
    # v3: measured duration wins when present: a 15 s blip during a rollout with errors isn't "not ready"
    loud = base | {"gateway_5xx": 300, "peak_pods_not_ready": 1}
    assert compare([fingerprint(loud | {"not_ready_seconds": 0}), fingerprint(loud | {"not_ready_seconds": 15})]) == (True, [])
    assert fingerprint(loud | {"not_ready_seconds": 60})["not_ready"]
