"""The first eval (step 4.4): inject → page the agent → grade its report against the answer key.

    for each run:
        run_scenario (in a thread) ─ injects, records ground truth, keeps the fault `observe` s, removes it
              │ on_injected
              ▼
        wait `page_after` s (the "alert" fires) ─► agent in a SEPARATE PROCESS, given only the alert text
              │                                     (it never sees run ids, scenario names or sre_bench)
              ▼
        grade: fault_type and root_cause_service vs sre_bench.ground_truth → sre_bench.agent_results
        spacing: wait so the next run's tools can't see this run's evidence (journal 018)

The grader (this process) holds the answer key; the agent process doesn't: separation by design.
Alerts are SYMPTOMS (what a monitoring rule would page on), chosen per scenario.
"""

import hashlib
import json
import random
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from runner import store
from runner.run import run_scenario
from runner.scenarios import SCENARIOS

REPO = Path(__file__).resolve().parents[3]
AGENT_DIR = REPO / "pagerless"
PROMPTS = AGENT_DIR / "src" / "pagerless" / "agent" / "prompts.py"

ALERTS = {
    "errors": "gateway 5xx error rate above 5% for the last minute",
    "latency": "gateway p95 latency above 1 s for the last 2 minutes",
    "rollout": "catalog Deployment rollout has not progressed for 2 minutes",
}
# The eval set: scenarios that a monitoring rule would actually page on, and which alert fires.
# (pod kills and catalog CPU stress cause ~no customer impact: nothing would page; the memory leak
# needs a longer window to OOM. They join in SRE-Bench, Phase 9.)
EVAL_SET = {
    "bad-deploy-catalog-errors": "errors",
    "partition-catalog-mongo": "errors",
    "partition-cart-redis": "errors",
    "delay-catalog": "latency",
    "cpu-stress-gateway": "latency",
    "bad-deploy-catalog-crash": "rollout",
    # step 9.1
    "delay-cart": "latency",
    "partition-cart-catalog": "errors",
    "delay-catalog-after-cart-restart": "latency",
    "partition-cart-redis-after-catalog-scale": "errors",
    "no-fault-false-alarm": "errors",                 # a false alarm: the right answer is "none"
    "no-fault-after-gateway-restart": "latency",
}


def plan(runs: int, seed: int) -> list[str]:
    """Every scenario once per round, shuffled (reproducible with the seed), until `runs` are planned."""
    rng, out = random.Random(seed), []
    while len(out) < runs:
        rnd = list(EVAL_SET)
        rng.shuffle(rnd)
        out += rnd
    return out[:runs]


def grade(truth: dict, report: dict | None) -> dict:
    if not report:
        return {"fault_type": False, "root_cause_service": False, "both": False}
    t = report.get("fault_type") == truth["fault_type"]
    s = report.get("root_cause_service") == truth["root_cause_service"]
    return {"fault_type": t, "root_cause_service": s, "both": t and s}


def prompt_version() -> str:
    """The prompt is part of the system under test: results are tagged with a hash of it."""
    return hashlib.sha256(PROMPTS.read_bytes()).hexdigest()[:12]


def code_version() -> dict:
    """Which code produced a result: the git commit, and whether runner/agent code had uncommitted edits
    (the first 10-run eval lost 3 runs to a runner edit made in the working tree: journal 019)."""
    def git(*args):
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True).stdout.strip()
    dirty = git("status", "--porcelain", "--", "chaos/runner/runner", "pagerless/src")
    return {"commit": git("rev-parse", "--short=12", "HEAD"), "dirty": bool(dirty)}


def run_agent(alert: str, timeout_s: int, log=print, agent_args: tuple[str, ...] = ()) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "investigation.json"
        cmd = ["uv", "run", "--directory", str(AGENT_DIR), "python", "-m", "pagerless.agent", "--out", str(out),
               *agent_args, alert]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return {"error": f"agent timed out after {timeout_s}s"}
        for line in r.stdout.splitlines():
            if line.lstrip().startswith(("step ", "📋", "⏹", "❌", "✅", "⏳", "↩️", "🛑", "📣", "🚨")):
                log(f"      agent: {line.strip()[:200]}")
        if not out.exists():
            return {"error": f"agent exited {r.returncode} without a result: {r.stderr.strip()[-300:]}"}
        return json.loads(out.read_text())


def one_run(name: str, *, observe: int, page_after: int, agent_timeout: int, log=print,
            agent_args: tuple[str, ...] = (), on_paged=None) -> dict:
    """agent_args: extra flags for the agent (step 9.2: --remediate auto). on_paged(): grader-side snapshot
    taken at the moment of the page (step 9.2: what a "blame the last rollout" baseline would see)."""
    scenario, alert = SCENARIOS[name], ALERTS[EVAL_SET[name]]
    injected = threading.Event()
    info: dict = {}

    def on_injected(run_id, at):
        info.update(run_id=run_id, injected_at=at)
        injected.set()

    def runner_thread():
        try:
            info["runner"] = run_scenario(scenario, jitter_max=30, cooldown=0, observe=observe,
                                          on_injected=on_injected, log=lambda m: log(f"   {m}"))
        except Exception as exc:  # noqa: BLE001 - recorded in the result
            info["runner_error"] = f"{type(exc).__name__}: {exc}"
            injected.set()

    th = threading.Thread(target=runner_thread, daemon=True)
    th.start()
    injected.wait(timeout=900)
    if "run_id" not in info:
        th.join(timeout=600)
        error = info.get("runner_error", "never injected")
        log(f"   ❌ not run: {error}")
        return {"scenario": name, "error": error}

    time.sleep(page_after)
    paged_at = time.time()
    snapshot = on_paged() if on_paged else None
    log(f"   📟 paging the agent: {alert!r}")
    inv = run_agent(alert, agent_timeout, log=log, agent_args=agent_args)
    answered_at = time.time()
    th.join()                                                     # fault removed, shop recovered

    with store.ground_truth_collection() as gt:
        truth_doc = gt.find_one({"run_id": info["run_id"]})
    truth = truth_doc["ground_truth"]
    report = inv.get("report")
    g = grade(truth, report)
    result = {
        "run_id": info["run_id"], "scenario": name, "alert": alert, "graded_at": datetime.now(timezone.utc),
        "truth": {"fault_type": truth["fault_type"], "root_cause_service": truth["root_cause_service"]},
        "answer": {k: (report or {}).get(k) for k in ("fault_type", "root_cause_service", "root_cause_component", "confidence")},
        "grade": g,
        "code": code_version(),
        "agent": {"models": inv.get("models"), "prompt_version": prompt_version(), "model_calls": inv.get("model_calls"),
                  "tool_calls": len(inv.get("steps", [])), "input_tokens": inv.get("input_tokens"),
                  "output_tokens": inv.get("output_tokens"), "stop_reason": inv.get("stop_reason"),
                  "error": inv.get("error")},
        "timing": {"paged_after_injection_s": round(paged_at - info["injected_at"], 1),
                   "answered_after_injection_s": round(answered_at - info["injected_at"], 1),
                   "investigation_s": inv.get("duration_s")},
        "investigation": inv,                                       # the full trail, for later evidence grading
        "at_page": snapshot,
        "injected_at": info["injected_at"],
        "recovered_at": (info.get("runner") or {}).get("recovered_at"),
    }
    with store.agent_results_collection() as ar:
        ar.insert_one(dict(result))
    mark = "✅" if g["both"] else ("⚠️" if g["fault_type"] or g["root_cause_service"] else "❌")
    log(f"   {mark} truth {truth['fault_type']}/{truth['root_cause_service']}  answer "
        f"{result['answer']['fault_type']}/{result['answer']['root_cause_service']}")
    return result


def run_eval(runs: int, *, seed: int = 1, spacing: int = 780, observe: int = 300, page_after: int = 45,
             agent_timeout: int = 420, log=print) -> list[dict]:
    schedule = plan(runs, seed)
    code = code_version()
    log(f"eval: {runs} runs, seed {seed}, prompt {prompt_version()}, code {code}, plan {schedule}")
    if code["dirty"]:
        log("   ⚠️ runner/agent code has uncommitted edits: run evals from a clean checkout (journal 019)")
    results = []
    for i, name in enumerate(schedule, 1):
        if i > 1:
            log(f"   spacing {spacing}s (so the tools can't see the previous run's evidence)")
            time.sleep(spacing)
        log(f"▶ [{i}/{runs}] {name}")
        results.append(one_run(name, observe=observe, page_after=page_after, agent_timeout=agent_timeout, log=log))
    print_summary(results, log)
    return results


def print_summary(results: list[dict], log=print) -> None:
    graded = [r for r in results if "grade" in r]
    if not graded:
        log("no graded runs")
        return
    n = len(graded)
    acc = {k: sum(r["grade"][k] for r in graded) for k in ("fault_type", "root_cause_service", "both")}
    log(f"\n📊 accuracy over {n} runs: fault_type {acc['fault_type']}/{n}, root_cause_service "
        f"{acc['root_cause_service']}/{n}, BOTH {acc['both']}/{n} ({100 * acc['both'] / n:.0f}%)")
    by = {}
    for r in graded:
        by.setdefault(r["scenario"], []).append(r["grade"]["both"])
    for name, oks in sorted(by.items()):
        log(f"   {name:<28} {sum(oks)}/{len(oks)}")
    toks = [r["agent"]["input_tokens"] or 0 for r in graded]
    secs = [r["timing"]["answered_after_injection_s"] for r in graded]
    log(f"   input tokens per investigation: median {sorted(toks)[n // 2]}, max {max(toks)}; "
        f"answer after injection: median {sorted(secs)[n // 2]:.0f}s")
    skipped = [r for r in results if "grade" not in r]
    failed = [r for r in graded if r["agent"].get("error")]
    for r in skipped:
        log(f"   ⚠️ not run (not counted): {r['scenario']}: {r['error'][:160]}")
    if failed:
        log(f"   ⚠️ {len(failed)} graded run(s) where the agent errored (counted as wrong)")
