"""One scenario run, start to finish (step 3.2).

  1. GATE      wait until the shop is in steady state (shoppers active, ~0 errors, all pods ready,
               no other chaos running). Never inject into a sick shop: the answer key would be wrong.
  2. JITTER    wait a random 0..N seconds, so the injection moment is unpredictable
  3. RECORD    write the ground truth (what, where, why) BEFORE injecting: status "injecting"
  4. INJECT    create the Chaos Mesh object; confirm what it actually hit (which pods); record it
               (bad deploy, step 3.3: roll out the broken image; record the new ReplicaSet)
  5. OBSERVE   let the fault play out for the scenario's observe time
  6. REMOVE    delete the Chaos Mesh object (always, even if something went wrong)
               (bad deploy: `kubectl rollout undo` to the revision recorded before injecting)
  7. RECOVER   wait for steady state again; record when it returned
  8. IMPACT    measure what the run cost (errors, latency, throttling) from Prometheus
  9. COOL-DOWN wait, so the next run's baseline isn't polluted by this one (lesson from journal 013)
"""

import random
import time
import uuid
from datetime import datetime, timezone

from runner import k8s, prom, store
from runner.scenarios import NS, BadDeploy, Decoy, NoFault, Scenario

RUNNER_VERSION = "0.3"   # 0.2: bad deploys (step 3.3); 0.3: decoys + negative tests (step 9.1)


def utc(ts: float | None = None) -> datetime:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), timezone.utc)


def wait_for_steady_state(timeout: int = 300, log=print) -> dict:
    deadline = time.time() + timeout
    while True:
        state = prom.steady_state()
        others = k8s.any_chaos_objects()
        if state["ok"] and not others:
            return state
        if time.time() > deadline:
            raise TimeoutError(f"shop not in steady state after {timeout}s: {state}, chaos objects: {others}")
        log(f"   waiting for steady state: {state} chaos objects: {len(others)}")
        time.sleep(10)


def wait_until_injected(kind: str, name: str, timeout: int = 60) -> list[str]:
    """Pods actually hit, as reported by Chaos Mesh."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        obj = k8s.get(kind, name, NS) or {}
        status = obj.get("status", {})
        records = [r["id"] for r in status.get("experiment", {}).get("containerRecords", []) or []]
        conditions = {c["type"]: c["status"] for c in status.get("conditions", []) or []}
        if records and (conditions.get("AllInjected") == "True" or kind == "PodChaos"):
            return records
        if conditions.get("Selected") == "False" and time.time() > deadline - timeout + 15:
            raise RuntimeError(f"{kind}/{name} selected no targets: {status}")
        time.sleep(2)
    raise TimeoutError(f"{kind}/{name} not injected within {timeout}s")


class ChaosFault:
    """Inject = create a Chaos Mesh object; remove = delete it."""

    def __init__(self, scenario: Scenario, run_id: str, observe: int | None = None):
        self.manifest = scenario.manifest(run_id)
        if observe is not None and "duration" in self.manifest["spec"]:
            # Keep the fault for the whole observation (e.g. while an agent investigates, step 4.3).
            self.manifest["spec"] = {**self.manifest["spec"], "duration": f"{observe}s"}
        self.kind, self.name = scenario.chaos_kind, self.manifest["metadata"]["name"]
        self.record = {"kind": self.kind, "namespace": NS, "name": self.name, "spec": self.manifest["spec"]}

    def check_baseline(self) -> None:
        pass

    def inject(self) -> list[str]:
        k8s.apply(self.manifest)
        return wait_until_injected(self.kind, self.name)

    def remove(self) -> None:
        k8s.delete(self.kind, self.name, NS)


class DeployFault:
    """Inject = roll out the bad release; remove = roll back to the revision that was running before."""

    def __init__(self, scenario: BadDeploy, run_id: str):
        self.s = scenario
        self.record = {"kind": "Deployment", "namespace": NS, "name": scenario.deployment,
                       "image": scenario.image, "previous_image": scenario.good_image}
        self.previous_revision: int | None = None

    def check_baseline(self) -> None:
        """Only start from the known-good release, fully rolled out (else the answer key is wrong)."""
        state = k8s.deployment_state(self.s.deployment, NS, self.s.container)
        if state["image"] != self.s.good_image or not state["rollout_complete"]:
            raise RuntimeError(f"{self.s.deployment} is not on {self.s.good_image} (fully rolled out): {state}")
        self.previous_revision = state["revision"]
        self.record["previous_revision"] = state["revision"]

    def inject(self) -> list[str]:
        k8s.release(self.s.deployment, NS, self.s.container, self.s.image)
        rs = k8s.new_replicaset(self.s.deployment, NS, self.previous_revision + 1)
        return [f"{NS}/replicaset/{rs}"]

    def remove(self) -> None:
        if self.previous_revision is None:
            return
        # Pagerless may have rolled it back already (step 9.2 runs with --remediate): rolling back gave the good
        # ReplicaSet a NEW revision number, so "undo to the previous revision" would fail. Nothing left to do.
        if k8s.deployment_state(self.s.deployment, NS, self.s.container)["image"] == self.s.good_image:
            return
        k8s.rollback(self.s.deployment, NS, self.previous_revision)


class NoFaultFault:
    """Negative test (step 9.1): inject nothing. The alert still fires; the right answer is "none"."""

    def __init__(self, scenario: NoFault, run_id: str):
        self.record = {"kind": "None"}

    def check_baseline(self) -> None:
        pass

    def inject(self) -> list[str]:
        return []

    def remove(self) -> None:
        pass


class DecoyChange:
    """A harmless change to an innocent service before the fault (step 9.1 red herrings), undone after."""

    def __init__(self, decoy: Decoy):
        self.d, self.replicas_before = decoy, None

    def apply(self, log=print) -> dict:
        target = f"deployment/{self.d.deployment}"
        if self.d.kind == "restart":
            k8s.kubectl("-n", NS, "rollout", "restart", target)
        else:
            self.replicas_before = int(k8s.kubectl("-n", NS, "get", target, "-o", "jsonpath={.spec.replicas}"))
            k8s.kubectl("-n", NS, "scale", target, f"--replicas={self.d.replicas}")
        k8s.kubectl("-n", NS, "rollout", "status", target, "--timeout=120s")
        log(f"   {self.d.describe()}: done at {utc():%H:%M:%S}, waiting {self.d.lead_seconds}s")
        return {"kind": self.d.kind, "deployment": self.d.deployment, "replicas": self.d.replicas or None,
                "at": utc(), "lead_seconds": self.d.lead_seconds}

    def undo(self) -> None:
        if self.d.kind == "scale" and self.replicas_before is not None:
            k8s.kubectl("-n", NS, "scale", f"deployment/{self.d.deployment}", f"--replicas={self.replicas_before}")


def run_scenario(scenario: Scenario | BadDeploy | NoFault, *, jitter_max: int = 30, cooldown: int = 120,
                 observe: int | None = None, on_injected=None, log=print) -> dict:
    """observe: seconds to keep the fault before removing it (default: the scenario's own observe_seconds).
    Chaos Mesh faults with a `duration` still end by themselves when that runs out.
    on_injected(run_id, injected_at): called right after injection (the eval pages the agent from it)."""
    run_id = uuid.uuid4().hex
    if isinstance(scenario, BadDeploy):
        fault = DeployFault(scenario, run_id)
    elif isinstance(scenario, NoFault):
        fault = NoFaultFault(scenario, run_id)
    else:
        fault = ChaosFault(scenario, run_id, observe)
    decoy = DecoyChange(scenario.decoy) if scenario.decoy else None
    log(f"▶ run {run_id[:8]}  scenario={scenario.name}")

    before = wait_for_steady_state(log=log)
    fault.check_baseline()
    log(f"   steady state OK: {before}")
    decoy_record = None
    if decoy:
        decoy_record = decoy.apply(log=log)
        time.sleep(scenario.decoy.lead_seconds)
        before = wait_for_steady_state(log=log)                  # the decoy itself must not be the incident
    jitter = random.randint(0, jitter_max)
    log(f"   jitter: injecting in {jitter}s")
    time.sleep(jitter)

    doc = {
        "run_id": run_id,
        "runner_version": RUNNER_VERSION,
        "scenario": scenario.name,
        "status": "injecting",
        "ground_truth": {
            "fault_type": scenario.fault_type,
            "root_cause_service": scenario.root_cause_service,
            "root_cause_component": scenario.root_cause_component,
            "description": scenario.description,
            "expected_symptoms": list(scenario.expected_symptoms),
            "decoy": scenario.decoy.describe() if scenario.decoy else None,
        },
        "decoy": decoy_record,
        "chaos": fault.record,
        "steady_state_before": before,
        "timeline": {"planned_at": utc()},
    }
    with store.ground_truth_collection() as gt:
        gt.insert_one(doc)

    injected_at = removed_at = None
    try:
        targets = fault.inject()
        injected_at = time.time()
        log(f"   injected at {utc(injected_at):%H:%M:%S} into {targets}")
        with store.ground_truth_collection() as gt:
            gt.update_one({"run_id": run_id}, {"$set": {"status": "injected", "targets": targets,
                                                        "timeline.injected_at": utc(injected_at)}})
        if on_injected:
            on_injected(run_id, injected_at)
        time.sleep(observe if observe is not None else scenario.observe_seconds)
    except Exception as exc:  # noqa: BLE001 - record any failure in the answer key, then clean up
        with store.ground_truth_collection() as gt:
            gt.update_one({"run_id": run_id}, {"$set": {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}})
        raise
    finally:
        fault.remove()  # ALWAYS remove the fault
        removed_at = time.time()
        log(f"   fault removed at {utc(removed_at):%H:%M:%S}")
        if decoy:
            decoy.undo()                                              # ALWAYS put the decoy back too

    after = wait_for_steady_state(log=log)
    recovered_at = time.time()
    log(f"   recovered at {utc(recovered_at):%H:%M:%S} ({recovered_at - injected_at:.0f}s after injection)")
    time.sleep(20)  # let Prometheus scrape the recovery before measuring
    cost = prom.impact(injected_at, recovered_at)
    with store.ground_truth_collection() as gt:
        gt.update_one({"run_id": run_id}, {"$set": {
            "status": "completed",
            "timeline.fault_removed_at": utc(removed_at),
            "timeline.recovered_at": utc(recovered_at),
            "timeline.time_to_recover_seconds": round(recovered_at - injected_at, 1),
            "steady_state_after": after,
            "impact": cost,
        }})
    log(f"   impact: {cost['gateway_5xx']} gateway 5xx of {cost['gateway_requests']} requests; "
        f"peak p95 {cost['peak_p95_ms_by_service']}; restarts {cost['container_restarts_by_pod']}; "
        f"OOMKilled {cost['oom_killed_pods']}")
    log(f"   cool-down {cooldown}s")
    time.sleep(cooldown)
    return {"run_id": run_id, "scenario": scenario.name, "impact": cost, "injected_at": injected_at,
            "recovered_at": recovered_at}
