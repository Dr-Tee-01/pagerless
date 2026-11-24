"""SRE-Bench (step 9.2, ADR-0037): many graded runs, resumable across days, scored against baselines.

    uv run python -m runner bench new --per-scenario 3 --seed 7           → a bench id + its fixed plan
    uv run python -m runner bench run <id> --max-runs 12 [--remediate auto]   (a day's batch; free LLM quota)
    uv run python -m runner bench report <id>                             → docs/bench/<id>/README.md + charts

Each run is one eval run (evaluate.one_run: inject → page after 45 s → agent in its own process → grade),
plus, grader-side and costing no LLM calls:
  - at the page: a snapshot of every Deployment's last rollout (for the "blame the last rollout" baseline)
  - with --remediate: the agent's remediation decision (did it fix it, when → MTTR)
At report time:
  - the correlator over each fault run's own window → MTTD (fault → first incident) and top-1/top-3 suspects,
    only where telemetry still covers the hour before the fault (Prometheus/Loki keep 48 h; older runs are
    "not measured", never counted as misses)
  - baselines: "last rollout" and "always the most common answer", graded exactly like the agent
  - 95 % Wilson intervals: with 36 runs, one run is ~3 points; the interval says how sure we can be
The plan is fixed at creation (seeded), so a batch interrupted or spread over days measures the same exam.
"""

from __future__ import annotations

import json
import math
import random
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from runner import k8s, store
from runner.evaluate import ALERTS, EVAL_SET, REPO, code_version, grade, one_run, prompt_version
from runner.scenarios import NS, SCENARIOS

LOOKBACK_S = 30 * 60          # the "last rollout" baseline only blames changes in the last 30 min
CORE = ("gateway", "cart", "catalog")


# ---------- plan ----------
def plan(names: list[str], per: int, seed: int) -> list[str]:
    """Every scenario once per round, rounds shuffled with the seed: interrupted benches stay balanced."""
    rng, out = random.Random(seed), []
    for _ in range(per):
        rnd = list(names)
        rng.shuffle(rnd)
        out += rnd
    return out


def new(per: int, seed: int, names: list[str] | None = None) -> str:
    names = names or list(EVAL_SET)
    bench_id = f"bench-{datetime.now(timezone.utc):%Y%m%d-%H%M}-s{seed}"
    with store.collection("bench") as b:
        b.insert_one({"_id": bench_id, "run_id": bench_id,       # store.collection() indexes run_id as unique
                      "plan": plan(names, per, seed), "per": per, "seed": seed,
                      "created": datetime.now(timezone.utc), "code": code_version(), "prompt": prompt_version()})
    return bench_id


def done_indexes(bench_id: str) -> set[int]:
    with store.agent_results_collection() as ar:
        return {d["bench"]["index"] for d in ar.find({"bench.id": bench_id}, {"bench": 1})}


# ---------- the "blame the last rollout" baseline: what it would see at the page ----------
def last_rollouts() -> dict:
    deps = json.loads(k8s.kubectl("-n", NS, "get", "deploy", "-o", "json"))["items"]
    out = {}
    for d in deps:
        cond = {c["type"]: c for c in d.get("status", {}).get("conditions", [])}.get("Progressing", {})
        out[d["metadata"]["name"]] = cond.get("lastUpdateTime")
    return {"at": time.time(), "last_rollout": out}


def last_rollout_answer(snapshot: dict | None) -> dict:
    if not snapshot:
        return {"fault_type": "unknown", "root_cause_service": "unknown"}
    recent = []
    for name, ts in snapshot["last_rollout"].items():
        if ts:
            t = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
            if snapshot["at"] - LOOKBACK_S <= t <= snapshot["at"]:
                recent.append((t, name))
    if not recent:
        return {"fault_type": "none", "root_cause_service": "none"}
    name = max(recent)[1]
    return {"fault_type": "bad_deploy", "root_cause_service": name if name in CORE else "unknown"}


# ---------- between runs: every run must start from the same shop ----------
BASE_REPLICAS = {"gateway": 2, "cart": 2, "catalog": 2, "orders": 1, "payment": 1, "notifier": 1}   # k8s/shop/*.yaml


def reset_shop(log=print) -> list[str]:
    """Undo whatever a run's remediation left behind (e.g. a scale-up after a wrong diagnosis, journal 035),
    so the next run is the same exam. Images aren't touched: bad releases are rolled back by the runner,
    and each BadDeploy's gate refuses to start from anything but the good image."""
    fixed = []
    for name, want in BASE_REPLICAS.items():
        have = int(k8s.kubectl("-n", NS, "get", f"deployment/{name}", "-o", "jsonpath={.spec.replicas}"))
        if have != want:
            k8s.kubectl("-n", NS, "scale", f"deployment/{name}", f"--replicas={want}")
            fixed.append(f"{name} {have}→{want}")
    for name in BASE_REPLICAS:
        k8s.kubectl("-n", NS, "rollout", "status", f"deployment/{name}", "--timeout=120s")
    if fixed:
        log(f"   ↺ reset to the baseline shop: {', '.join(fixed)}")
    return fixed


# ---------- before each run: is the MACHINE healthy? (journal 035: an overloaded VM made probes time out) ----------
MAX_LOAD = 8.0          # the Mac's 1-minute load average (10 cores); above it, probes start timing out


def host_load() -> float:
    import os
    return os.getloadavg()[0]


def prometheus_ready() -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen("http://localhost:8009/-/ready", timeout=5) as r:
            return r.status == 200
    except OSError:
        return False


def wait_calm(timeout_s: int = 900, log=print, sleep=time.sleep) -> float | None:
    """Wait until Prometheus answers and the Mac isn't overloaded. → the load, or None if it never calmed."""
    deadline = time.time() + timeout_s
    while True:
        load = host_load()
        if load < MAX_LOAD and prometheus_ready():
            return round(load, 1)
        if time.time() > deadline:
            return None
        log(f"   ⏸  machine busy (load {load:.1f}, Prometheus {'up' if prometheus_ready() else 'DOWN'}): waiting")
        sleep(30)


# ---------- run ----------
def run(bench_id: str, max_runs: int, *, spacing: int = 780, remediate: str | None = None, log=print) -> int:
    with store.collection("bench") as b:
        bench = b.find_one({"_id": bench_id})
    todo = [(i, n) for i, n in enumerate(bench["plan"]) if i not in done_indexes(bench_id)][:max_runs]
    code = code_version()
    log(f"{bench_id}: {len(todo)} runs this batch, {len(bench['plan']) - len(done_indexes(bench_id))} left; "
        f"prompt {prompt_version()}, code {code}, remediate {remediate}")
    if code["dirty"]:
        log("   ⚠️ runner/agent code has uncommitted edits: run benches from a clean worktree (journal 019)")
    for k, (i, name) in enumerate(todo):
        if k:
            log(f"   spacing {spacing}s")
            time.sleep(spacing)
        log(f"▶ [{i + 1}/{len(bench['plan'])}] {name}")
        load = wait_calm(log=log)
        if load is None:
            log("   🛑 the machine stayed overloaded for 15 min: batch stopped (nothing counted)")
            break
        args = ("--remediate", remediate) if remediate else ()
        r = one_run(name, observe=300, page_after=45, agent_timeout=600, log=log, agent_args=args,
                    on_paged=last_rollouts)
        ag = r.get("agent") or {}
        if "run_id" in r and ag.get("error") and not ag.get("tool_calls") and not ag.get("model_calls"):
            # The agent never started (no key, no quota, crash): that's the harness, not the agent.
            # Leave the run untagged (it'll be retried) and stop: the next runs would fail the same way.
            log(f"   🛑 infrastructure failure, not counted, batch stopped: {ag['error'][-200:]}")
            break
        reset = reset_shop(log=log)
        if "run_id" in r:
            with store.agent_results_collection() as ar:
                ar.update_one({"run_id": r["run_id"]}, {"$set": {"bench": {"id": bench_id, "index": i,
                                                                           "remediate": remediate, "reset": reset,
                                                                           "host_load": load}}})
    return len(todo)


# ---------- report ----------
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def kind(name: str) -> str:
    s = SCENARIOS[name]
    if s.fault_type == "none":
        return "negative"
    return "red herring" if s.decoy else "failure"


HISTORY_NEEDED_S = 3600   # the seasonal baseline (6 simulated days) and log patterns train on the hour before
RETENTION_S = 48 * 3600   # Loki and Tempo keep 48 h; Prometheus 2 d (k8s/observability/*values.yaml)


def telemetry_since(now: float | None = None) -> float:
    """Oldest moment the detectors can still read: Prometheus's lowest sample, never older than Loki's 48 h."""
    from runner.prom import scalar
    now = now or time.time()
    lowest = scalar("min(prometheus_tsdb_lowest_timestamp)") / 1000 or now
    return max(lowest, now - RETENTION_S)


def correlated(results: list[dict], since: float, log=print, run=None) -> dict:
    """run_id → incidents for every fault run whose telemetry is still kept; others stay out (= not measured)."""
    run = run or correlate
    out = {}
    for r in results:
        inj = r.get("injected_at")
        if not inj or r["truth"]["fault_type"] == "none" or inj - HISTORY_NEEDED_S < since:
            continue
        end = (r.get("recovered_at") or inj + 400) + 300
        incs = run(inj - 300, end, log=log)
        if incs is None:          # the correlator itself failed (e.g. no training data after the Mac slept)
            log(f"   run {r['run_id'][:8]}: correlator failed → not measured")
            continue
        out[r["run_id"]] = incs
    log(f"correlator: {len(out)} fault runs measured, "
        f"{sum(1 for r in results if r['truth']['fault_type'] != 'none') - len(out)} not (telemetry expired or correlator failed)")
    return out


def correlate(start: float, end: float, log=print) -> list[dict] | None:
    """The step 6.4 correlator over a window (pagerless side, no LLM): incidents with ranked suspects; None = failed."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "inc.json"
        cmd = ["uv", "run", "--directory", str(REPO / "pagerless"), "python", "-m", "pagerless.correlator", "run",
               "--from", datetime.fromtimestamp(start, timezone.utc).isoformat(),
               "--to", datetime.fromtimestamp(end, timezone.utc).isoformat(), "--out", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if not out.exists():
            log(f"   ⚠️ correlator failed: {r.stderr.strip()[-300:]}")
            return None
        return json.loads(out.read_text())["incidents"]


def score(results: list[dict], incidents: list[dict] | dict | None) -> dict:
    """Pure function (tested): per run → agent / baselines / correlator grades, MTTD, time to diagnosis, MTTR.

    `incidents`: one list for the whole period, or {run_id: list} per run (a run missing = not measured)."""
    truths = [(r["truth"]["fault_type"], r["truth"]["root_cause_service"]) for r in results]
    common = max(set(t for t in truths if t[0] != "none"), key=truths.count) if truths else ("none", "none")
    rows = []
    for r in results:
        t = r["truth"]
        inj = r.get("injected_at")
        row = {"scenario": r["scenario"], "kind": kind(r["scenario"]), "truth": f"{t['fault_type']}/{t['root_cause_service']}",
               "agent": r["grade"]["both"], "agent_service": r["grade"]["root_cause_service"],
               "answer": f"{r['answer'].get('fault_type')}/{r['answer'].get('root_cause_service')}",
               "baseline_last_rollout": grade(t, last_rollout_answer(r.get("at_page")))["both"],
               "baseline_common": grade(t, {"fault_type": common[0], "root_cause_service": common[1]})["both"],
               "time_to_diagnosis_s": (r.get("timing") or {}).get("answered_after_injection_s"),
               "mttd_s": None, "corr_top1": None, "corr_top3": None, "remediation": None, "mttr_s": None}
        incs = incidents.get(r.get("run_id")) if isinstance(incidents, dict) else incidents
        if incs is not None and inj and t["fault_type"] != "none":
            end = r.get("recovered_at") or inj + 400
            hits = sorted((i for i in incs if i["start"] <= end and i["end"] >= inj), key=lambda i: i["start"])
            if hits:
                row["mttd_s"] = round(max(0.0, hits[0]["start"] - inj), 1)
                ranked = [s for s, _ in hits[0].get("suspects", [])]
                owner = hits[0].get("top_service")
                row["corr_top1"] = owner == t["root_cause_service"]
                row["corr_top3"] = t["root_cause_service"] in ranked[:3] or row["corr_top1"]
            else:
                row["corr_top1"] = row["corr_top3"] = False
        rem = (r.get("investigation") or {}).get("remediation")
        if rem:
            row["remediation"] = rem.get("outcome")
            row["acted_on_wrong_diagnosis"] = rem.get("outcome") in ("done", "reverted", "failed") and not row["agent"]
            # MTTR only when the action followed a correct diagnosis: a scale-up done on a wrong one fixed nothing
            if rem.get("outcome") == "done" and row["agent"] and rem.get("ended") and inj:
                row["mttr_s"] = round(datetime.fromisoformat(rem["ended"]).timestamp() - inj, 1)
        rows.append(row)
    return {"rows": rows, "common_answer": "/".join(common)}


def summarise(rows: list[dict]) -> dict:
    def acc(key, sel=lambda r: True):
        xs = [r[key] for r in rows if sel(r) and r[key] is not None]
        k, n = sum(map(bool, xs)), len(xs)
        lo, hi = wilson(k, n)
        return {"k": k, "n": n, "pct": round(100 * k / n) if n else None, "ci": [round(100 * lo), round(100 * hi)]}

    def median(key):
        xs = sorted(r[key] for r in rows if r[key] is not None)
        return xs[len(xs) // 2] if xs else None

    out = {"all": {m: acc(m) for m in ("agent", "baseline_last_rollout", "baseline_common", "corr_top1", "corr_top3")}}
    for k in ("failure", "red herring", "negative"):
        out[k] = {m: acc(m, lambda r, k=k: r["kind"] == k) for m in ("agent", "baseline_last_rollout", "baseline_common")}
    out["median_time_to_diagnosis_s"] = median("time_to_diagnosis_s")
    out["median_mttd_s"] = median("mttd_s")
    out["median_mttr_s"] = median("mttr_s")
    out["remediations"] = {o: sum(r["remediation"] == o for r in rows) for o in {r["remediation"] for r in rows} if o}
    out["acted_on_wrong_diagnosis"] = sum(bool(r.get("acted_on_wrong_diagnosis")) for r in rows)
    out["fixed_after_right_diagnosis"] = sum(r["mttr_s"] is not None for r in rows)
    return out


def chart(summary: dict, rows: list[dict], out: Path) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    files = []
    groups = ["failure", "red herring", "negative"]
    who = [("agent", "Pagerless agent"), ("baseline_last_rollout", "blame last rollout"), ("baseline_common", "always most common")]
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    w = 0.26
    for j, (key, label) in enumerate(who):
        vals = [summary[g][key]["pct"] or 0 for g in groups]
        lo = [v - summary[g][key]["ci"][0] for g, v in zip(groups, vals)]
        hi = [summary[g][key]["ci"][1] - v for g, v in zip(groups, vals)]
        ax.bar([i + (j - 1) * w for i in range(len(groups))], vals, w, yerr=[lo, hi], capsize=3, label=label)
    ax.set_xticks(range(len(groups)), [f"{g}\n(n={summary[g]['agent']['n']})" for g in groups])
    ax.set_ylabel("root cause right (%)")
    ax.set_ylim(0, 105)
    ax.legend(frameon=False, fontsize=8)
    ax.set_title("SRE-Bench: accuracy with 95 % intervals")
    fig.tight_layout()
    fig.savefig(out / "accuracy.png", dpi=140)
    files.append("accuracy.png")
    plt.close(fig)

    by = {}
    for r in rows:
        by.setdefault(r["scenario"], []).append(r["agent"])
    names = sorted(by, key=lambda n: (kind(n), n))
    fig, ax = plt.subplots(figsize=(7.5, 0.32 * len(names) + 1))
    ax.barh(range(len(names)), [100 * sum(by[n]) / len(by[n]) for n in names])
    ax.set_yticks(range(len(names)), [f"{n} ({sum(by[n])}/{len(by[n])})" for n in names], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("agent right (%)")
    ax.set_title("Per scenario")
    fig.tight_layout()
    fig.savefig(out / "per-scenario.png", dpi=140)
    files.append("per-scenario.png")
    plt.close(fig)
    return files


def report(bench_id: str, log=print) -> Path:
    with store.agent_results_collection() as ar:
        results = list(ar.find({"bench.id": bench_id}, sort=[("bench.index", 1)]))
    if not results:
        raise SystemExit(f"no results for {bench_id}")
    since = telemetry_since()
    log(f"telemetry kept since {datetime.fromtimestamp(since, timezone.utc):%Y-%m-%d %H:%M} UTC; correlating each run …")
    incidents = correlated(results, since, log=log)
    sc = score(results, incidents)
    sm = summarise(sc["rows"])
    out = REPO / "docs" / "bench" / bench_id
    out.mkdir(parents=True, exist_ok=True)
    pics = chart(sm, sc["rows"], out)
    fmt = lambda a: f"{a['k']}/{a['n']} = **{a['pct']} %** (95 %: {a['ci'][0]}–{a['ci'][1]} %)" if a["n"] else "—"  # noqa: E731
    lines = [f"# SRE-Bench report: `{bench_id}`", "",
             f"{len(results)} graded runs · prompts {sorted({r['agent']['prompt_version'] for r in results})} · "
             f"models {sorted({m for r in results for m in (r['agent'].get('models') or [])})} · "
             f"remediation {sorted({str((r.get('bench') or {}).get('remediate')) for r in results})}", "",
             "## Root cause (fault type AND service right)", "| | Pagerless agent | Blame last rollout | Always most common |",
             "|---|---|---|---|"]
    for g in ("failure", "red herring", "negative"):
        lines.append(f"| {g} | {fmt(sm[g]['agent'])} | {fmt(sm[g]['baseline_last_rollout'])} | {fmt(sm[g]['baseline_common'])} |")
    lines.append(f"| **all** | {fmt(sm['all']['agent'])} | {fmt(sm['all']['baseline_last_rollout'])} | "
                 f"{fmt(sm['all']['baseline_common'])} |")
    lines += ["", f"*Always most common* = always answers `{sc['common_answer']}`.", "",
              "## Detection and repair",
              f"- Detection measured on {sm['all']['corr_top1']['n']} fault runs; the rest are not measured: their telemetry "
              f"is older than the 48 h kept (oldest {datetime.fromtimestamp(since, timezone.utc):%Y-%m-%d %H:%M} UTC), or the "
              f"correlator had no training data (the Mac was asleep before the run).",
              f"- Correlator suspects (service only): top-1 {fmt(sm['all']['corr_top1'])}, "
              f"top-3 {fmt(sm['all']['corr_top3'])}",
              f"- Median MTTD (fault → first incident): **{sm['median_mttd_s']} s**; resolution 30 s (metrics) to "
              f"60 s (log patterns), so 0 means the first alert's time slot contained the fault",
              f"- Median time to diagnosis (fault → agent's report; the page comes 45 s after the fault): "
              f"**{sm['median_time_to_diagnosis_s']} s**",
              f"- Remediation outcomes: {sm['remediations'] or 'none (run without --remediate)'}",
              f"- Automatic actions after a **wrong** diagnosis: **{sm['acted_on_wrong_diagnosis']}** "
              f"(the guard allowed them as low-risk, e.g. scale +1; they fixed nothing)",
              f"- Fixed by Pagerless after a right diagnosis: **{sm['fixed_after_right_diagnosis']}**; "
              f"median MTTR over those: **{sm['median_mttr_s']} s**", ""]
    lines += [f"![{p}]({p})" for p in pics]
    lines += ["", "## Every run", "| # | scenario | kind | truth | agent answer | ✓ | last-rollout ✓ | MTTD s | remediation |",
              "|---|---|---|---|---|---|---|---|---|"]
    for i, (r, row) in enumerate(zip(results, sc["rows"]), 1):
        lines.append(f"| {i} | {row['scenario']} | {row['kind']} | {row['truth']} | {row['answer']} | "
                     f"{'✅' if row['agent'] else '❌'} | {'✅' if row['baseline_last_rollout'] else '❌'} | "
                     f"{row['mttd_s'] if row['mttd_s'] is not None else '—'} | {row['remediation'] or '—'} |")
    path = out / "README.md"
    path.write_text("\n".join(lines) + "\n")
    (out / "summary.json").write_text(json.dumps({"summary": sm, "rows": sc["rows"]}, indent=1, default=str))
    log(f"📄 {path}")
    return path


# ---------- step 9.3: the same scenarios, different agent versions ----------
def versions(sets: dict[str, list[dict]], labels: dict[str, str], scenarios: list[str]) -> list[dict]:
    """Pure (tested): per agent version → accuracy with a Wilson interval, overall and per scenario."""
    out = []
    for bench_id, rs in sets.items():
        rs = [r for r in rs if r["scenario"] in scenarios]
        k, n = sum(bool(r["grade"]["both"]) for r in rs), len(rs)
        lo, hi = wilson(k, n)
        out.append({"label": labels[bench_id], "bench": bench_id, "k": k, "n": n,
                    "pct": round(100 * k / n) if n else None, "ci": [round(100 * lo), round(100 * hi)],
                    "prompts": sorted({r["agent"]["prompt_version"] for r in rs}),
                    "per_scenario": {s: [sum(bool(r["grade"]["both"]) for r in rs if r["scenario"] == s),
                                         sum(r["scenario"] == s for r in rs)] for s in scenarios}})
    return out


def compare(pairs: list[tuple[str, str]], scenarios: list[str] | None = None, name: str = "ablation", log=print) -> Path:
    """`pairs` = [(label, bench_id), …] in order (v1, v2, …); only scenarios every bench ran are compared."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    with store.agent_results_collection() as ar:
        sets = {b: list(ar.find({"bench.id": b})) for _, b in pairs}
    common = set.intersection(*({r["scenario"] for r in rs} for rs in sets.values()))
    scenarios = sorted(common & set(scenarios) if scenarios else common)
    vs = versions(sets, {b: label for label, b in pairs}, scenarios)
    out = REPO / "docs" / "bench" / name
    out.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(5.5, 3.4))
    xs = range(len(vs))
    ax.bar(xs, [v["pct"] or 0 for v in vs], yerr=[[(v["pct"] or 0) - v["ci"][0] for v in vs], [v["ci"][1] - (v["pct"] or 0) for v in vs]],
           capsize=4, color=["#9aa5b1"] + ["#2a6fdb"] * (len(vs) - 1))
    ax.set_xticks(list(xs), [f"{v['label']}\n{v['k']}/{v['n']}" for v in vs])
    ax.set_ylim(0, 100); ax.set_ylabel("root cause right (%)")
    ax.set_title("Agent versions on the same scenarios (95 % intervals)")
    fig.tight_layout(); fig.savefig(out / "versions.png", dpi=150); plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 0.45 * len(scenarios) + 1.2))
    h = 0.8 / len(vs)
    for j, v in enumerate(vs):
        ax.barh([i + j * h for i in range(len(scenarios))],
                [100 * v["per_scenario"][s][0] / max(1, v["per_scenario"][s][1]) for s in scenarios], h, label=v["label"])
    ax.set_yticks([i + h * (len(vs) - 1) / 2 for i in range(len(scenarios))], scenarios, fontsize=8)
    ax.set_xlim(0, 100); ax.set_xlabel("right (%)"); ax.legend(fontsize=8); ax.invert_yaxis()
    fig.tight_layout(); fig.savefig(out / "per-scenario.png", dpi=150); plt.close(fig)

    lines = [f"# Ablation: {' → '.join(v['label'] for v in vs)}", "",
             f"Same {len(scenarios)} scenarios for every version: {', '.join(scenarios)}.", "",
             "| version | prompt | right | 95 % interval |", "|---|---|---|---|"]
    lines += [f"| {v['label']} | {', '.join(v['prompts'])} | {v['k']}/{v['n']} = **{v['pct']} %** | {v['ci'][0]}–{v['ci'][1]} % |" for v in vs]
    lines += ["", "![versions](versions.png)", "![per scenario](per-scenario.png)", "",
              "| scenario | " + " | ".join(v["label"] for v in vs) + " |", "|---|" + "---|" * len(vs)]
    lines += [f"| {s} | " + " | ".join(f"{v['per_scenario'][s][0]}/{v['per_scenario'][s][1]}" for v in vs) + " |" for s in scenarios]
    (out / "README.md").write_text("\n".join(lines) + "\n")
    (out / "versions.json").write_text(json.dumps(vs, indent=1))
    log(f"📄 {out / 'README.md'}")
    return out / "README.md"
