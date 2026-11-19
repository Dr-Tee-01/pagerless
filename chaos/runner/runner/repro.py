"""Is each scenario reproducible? (step 9.1) Run it N times and compare FINGERPRINTS of its impact.

A benchmark question is only fair if it's the same question every time. A fingerprint is deliberately
coarse, so normal noise doesn't count as a difference, while a different failure mode does:

    errors       none (< 0.5 %) | some (< 5 %) | many (>= 5 %)     of gateway requests, injection → recovery
    slow         services whose p95 reached 500 ms
    not_ready    did any shop pod go not-ready?
    restarts     did any container restart?   oom: was any OOMKilled?
    throttled    services with a pod > 50 % CPU-throttled

    uv run python -m runner repro [scenario ...] --runs 2      (no agent, no LLM: the runner alone)
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from runner.run import run_scenario
from runner.scenarios import SCENARIOS

RESULTS = Path(__file__).resolve().parents[3] / "bench" / "results"      # git-ignored


def _app(pod: str) -> str:
    return pod.split("-")[0]


GRADED = ("gateway", "cart", "catalog")   # the services the benchmark grades (the agent's vocabulary)


def fingerprint(impact: dict) -> dict:
    """v2 (journal 034). Three changes from v1, each from an artifact seen in the first repro batch:
      errors: yes/no (>= 0.5 %) instead of none/some/many: the 5 % edge split two scenarios whose share
              of failing requests depends on the traffic MIX (add-to-cart vs browsing) at that time of day
      slow:   graded services only: whether bystander `orders` slows depends on a checkout happening
      not_ready: only together with errors or slowness: a pod not-ready for a few seconds during a
              restart is caught by the 30 s sampling only sometimes (pod kills, rolling updates)"""
    req, err = impact.get("gateway_requests") or 0, impact.get("gateway_5xx") or 0
    ratio = err / req if req else 0.0
    errors = ratio >= 0.005
    slow = sorted(a for a, ms in (impact.get("peak_p95_ms_by_service") or {}).items() if ms >= 500 and a in GRADED)
    return {
        "errors": errors,
        "slow": slow,
        # v3: the measured duration when the run has it (>= 30 s = at least 2 samples); v2 rule for older runs
        "not_ready": (impact["not_ready_seconds"] >= 30) if "not_ready_seconds" in impact
                     else (impact.get("peak_pods_not_ready") or 0) > 0 and (errors or bool(slow)),
        "restarts": bool(impact.get("container_restarts_by_pod")),
        "oom": bool(impact.get("oom_killed_pods")),
        "throttled": sorted({_app(p) for p, pct in (impact.get("peak_cpu_throttled_pct_by_pod") or {}).items() if pct > 50}),
    }


def rescore(path: Path, log=print) -> list[dict]:
    """Re-apply the CURRENT fingerprint to a saved batch (impacts are stored raw: no re-run needed)."""
    out = []
    for o in json.loads(path.read_text()):
        prints = [fingerprint(i) for i in o["impacts"]]
        ok, diffs = compare(prints)
        out.append({"scenario": o["scenario"], "v1": o["reproducible"], "v1_differs": o["differs_in"],
                    "v2": ok, "v2_differs": diffs, "fingerprint": prints[0]})
        log(f"  {o['scenario']:<42} v1 {'✅' if o['reproducible'] else '❌ ' + ','.join(o['differs_in']):<16} "
            f"v2 {'✅' if ok else '❌ ' + ','.join(diffs)}")
    log(f"\nv1 {sum(o['v1'] for o in out)}/{len(out)} · v2 {sum(o['v2'] for o in out)}/{len(out)} reproducible")
    return out


def compare(prints: list[dict]) -> tuple[bool, list[str]]:
    """Reproducible = every run has the same fingerprint. Returns (ok, the fields that differed)."""
    diffs = sorted({k for p in prints[1:] for k in p if p[k] != prints[0][k]})
    return not diffs, diffs


def repro(names: list[str], runs: int = 2, cooldown: int = 120, log=print) -> list[dict]:
    out = []
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"repro-{datetime.now(timezone.utc):%Y%m%dT%H%M}.json"
    for name in names:
        prints, impacts = [], []
        for i in range(runs):
            log(f"\n=== {name} run {i + 1}/{runs}")
            r = run_scenario(SCENARIOS[name], jitter_max=10, cooldown=cooldown, log=log)
            impacts.append(r["impact"])
            prints.append(fingerprint(r["impact"]))
            log(f"   fingerprint: {json.dumps(prints[-1])}")
        ok, diffs = compare(prints)
        out.append({"scenario": name, "reproducible": ok, "differs_in": diffs, "fingerprints": prints,
                    "impacts": impacts, "at": time.time()})
        log(f"   → {'✅ reproducible' if ok else '❌ differs in ' + ', '.join(diffs)}")
        path.write_text(json.dumps(out, indent=1, default=str))      # after every scenario: survives a crash
    log(f"\n{sum(o['reproducible'] for o in out)}/{len(out)} reproducible · {path}")
    return out
