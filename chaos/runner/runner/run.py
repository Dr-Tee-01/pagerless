"""One scenario run, start to finish (step 3.2).

  1. GATE      wait until the shop is in steady state (shoppers active, ~0 errors, all pods ready,
               no other chaos running). Never inject into a sick shop: the answer key would be wrong.
  2. JITTER    wait a random 0..N seconds, so the injection moment is unpredictable
  3. RECORD    write the ground truth (what, where, why) BEFORE injecting: status "injecting"
  4. INJECT    create the Chaos Mesh object; confirm what it actually hit (which pods); record it
  5. OBSERVE   let the fault play out for the scenario's observe time
  6. REMOVE    delete the Chaos Mesh object (always, even if something went wrong)
  7. RECOVER   wait for steady state again; record when it returned
  8. IMPACT    measure what the run cost (errors, latency, throttling) from Prometheus
  9. COOL-DOWN wait, so the next run's baseline isn't polluted by this one (lesson from journal 013)
"""

import random
import time
import uuid
from datetime import datetime, timezone

from runner import k8s, prom, store
from runner.scenarios import NS, Scenario

RUNNER_VERSION = "0.1"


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


def run_scenario(scenario: Scenario, *, jitter_max: int = 30, cooldown: int = 120, log=print) -> dict:
    run_id = uuid.uuid4().hex
    manifest = scenario.manifest(run_id)
    name, kind = manifest["metadata"]["name"], scenario.chaos_kind
    log(f"▶ run {run_id[:8]}  scenario={scenario.name}")

    before = wait_for_steady_state(log=log)
    log(f"   steady state OK: {before}")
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
        },
        "chaos": {"kind": kind, "namespace": NS, "name": name, "spec": scenario.spec},
        "steady_state_before": before,
        "timeline": {"planned_at": utc()},
    }
    with store.ground_truth_collection() as gt:
        gt.insert_one(doc)

    injected_at = removed_at = None
    try:
        k8s.apply(manifest)
        targets = wait_until_injected(kind, name)
        injected_at = time.time()
        log(f"   injected at {utc(injected_at):%H:%M:%S} into {targets}")
        with store.ground_truth_collection() as gt:
            gt.update_one({"run_id": run_id}, {"$set": {"status": "injected", "targets": targets,
                                                        "timeline.injected_at": utc(injected_at)}})
        time.sleep(scenario.observe_seconds)
    except Exception as exc:  # noqa: BLE001 - record any failure in the answer key, then clean up
        with store.ground_truth_collection() as gt:
            gt.update_one({"run_id": run_id}, {"$set": {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}})
        raise
    finally:
        k8s.delete(kind, name, NS)  # ALWAYS remove the fault
        removed_at = time.time()
        log(f"   fault removed at {utc(removed_at):%H:%M:%S}")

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
        f"peak p95 {cost['peak_p95_ms_by_service']}")
    log(f"   cool-down {cooldown}s")
    time.sleep(cooldown)
    return {"run_id": run_id, "scenario": scenario.name, "impact": cost}
