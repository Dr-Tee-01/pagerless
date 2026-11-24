"""Command line for the scenario runner (step 3.2). From chaos/runner:

  uv run python -m runner list                          # the scenario catalogue
  uv run python -m runner validate                      # dry-run every manifest against the cluster
  uv run python -m runner run delay-catalog             # one specific scenario
  uv run python -m runner run --random --count 3        # random scenarios, back to back
  uv run python -m runner history --n 10                # the answer key (latest runs)
  uv run python -m runner eval --runs 10                 # step 4.4: inject → page the agent → grade (hours!)
  uv run python -m runner eval-report                   # accuracy from sre_bench.agent_results
  uv run python -m runner detect-eval <alerts.json>     # a detector's precision/recall/MTTD (step 6.2)
  uv run python -m runner incident-eval <incidents.json> # the correlator: incidents per fault, top suspect (step 6.4)
  uv run python -m runner cleanup                       # remove any chaos the runner left behind,
                                                        # roll back a Deployment left on a bad release
"""

import argparse
import random
import sys

from runner import k8s, store
from runner.run import run_scenario
from runner.scenarios import DEPLOYS, NS, SCENARIOS, BadDeploy, NoFault


def cmd_list(_args) -> None:
    for s in SCENARIOS.values():
        print(f"  {s.name:<26} {s.fault_type:<18} root cause: {s.root_cause_service:<8} {s.root_cause_component}")


def validate_one(s) -> str:
    decoy = ""
    if s.decoy:                                     # the innocent target must exist
        k8s.kubectl("-n", NS, "get", f"deployment/{s.decoy.deployment}", "-o", "name")
        decoy = f"  + {s.decoy.describe()}"
    if isinstance(s, NoFault):
        return "nothing to inject (negative test)" + decoy
    if isinstance(s, BadDeploy):
        # The API server checks the deployment and container exist; the image must be on every node.
        out = k8s.kubectl("-n", NS, "set", "image", f"deployment/{s.deployment}", f"{s.container}={s.image}",
                          "--dry-run=server").strip()
        missing = k8s.nodes_missing_image(s.image)
        return out + (f"  ⚠️ image not loaded on {missing}" if missing else "  (image on all workers)") + decoy
    return k8s.apply(s.manifest("0" * 32), dry_run=True) + decoy


def cmd_validate(_args) -> None:
    for s in SCENARIOS.values():
        print(f"  {s.name:<26} {validate_one(s)}")


def cmd_run(args) -> None:
    if args.random:
        names = [random.choice(list(SCENARIOS)) for _ in range(args.count)]
    elif args.scenario in SCENARIOS:
        names = [args.scenario] * args.count
    else:
        sys.exit(f"unknown scenario {args.scenario!r}; see `python -m runner list`")
    for name in names:
        run_scenario(SCENARIOS[name], jitter_max=args.jitter, cooldown=args.cooldown, observe=args.observe)


def cmd_history(args) -> None:
    with store.ground_truth_collection() as gt:
        for d in gt.find({}, sort=[("timeline.planned_at", -1)], limit=args.n):
            t, g, imp = d.get("timeline", {}), d["ground_truth"], d.get("impact", {})
            injected = t.get("injected_at")
            print(f"  {d['run_id'][:8]}  {injected:%H:%M:%S}" if injected else f"  {d['run_id'][:8]}  --:--:--", end="")
            print(f"  {d['status']:<9} {d['scenario']:<24} {g['fault_type']:<18} → {g['root_cause_service']:<8}"
                  f" recover {t.get('time_to_recover_seconds', '-')}s  5xx {imp.get('gateway_5xx', '-')}/{imp.get('gateway_requests', '-')}"
                  f"  targets {d.get('targets', [])}")


def cmd_eval(args) -> None:
    from runner.evaluate import run_eval

    run_eval(args.runs, seed=args.seed, spacing=args.spacing, observe=args.observe, page_after=args.page_after)


def cmd_detect_eval(args) -> None:
    from runner.detect_eval import evaluate_file

    evaluate_file(args.file)


def cmd_eval_report(args) -> None:
    from runner.evaluate import print_summary

    with store.agent_results_collection() as ar:
        q = {"agent.prompt_version": args.prompt} if args.prompt else {}
        results = list(ar.find(q, {"investigation": 0}, sort=[("graded_at", -1)], limit=args.n))
    for r in reversed(results):
        g, a, t = r["grade"], r["answer"], r["truth"]
        print(f"  {r['run_id'][:8]} {r['graded_at']:%H:%M} {'✅' if g['both'] else '❌'} {r['scenario']:<28} "
              f"truth {t['fault_type']}/{t['root_cause_service']:<8} answer {a['fault_type']}/{a['root_cause_service']}"
              f"  prompt {r['agent']['prompt_version']}")
    print_summary(results)


def cmd_cleanup(_args) -> None:
    leftovers = k8s.runner_chaos_objects()
    for o in leftovers:
        k8s.delete(o["kind"], o["metadata"]["name"], o["metadata"]["namespace"])
        print(f"  deleted {o['kind']}/{o['metadata']['name']}")
    print(f"  {len(leftovers)} leftover(s) removed")
    for s in {(d.deployment, d.container, d.good_image) for d in DEPLOYS.values()}:
        name, container, good = s
        state = k8s.deployment_state(name, NS, container)
        if state["image"] != good:
            print(f"  ⚠️ {name} runs {state['image']}, not {good}: rolling back to the previous revision")
            k8s.kubectl("-n", NS, "rollout", "undo", f"deployment/{name}")
            k8s.kubectl("-n", NS, "rollout", "status", f"deployment/{name}", "--timeout=180s")


def cmd_bench(a) -> None:
    from runner import bench
    if a.bench_cmd == "new":
        from runner.evaluate import EVAL_SET
        unknown = set(a.scenarios) - set(EVAL_SET)
        if unknown:
            raise SystemExit(f"unknown scenarios: {sorted(unknown)}")
        print(bench.new(a.per_scenario, a.seed, a.scenarios or None))
    elif a.bench_cmd == "run":
        bench.run(a.id, a.max_runs, spacing=a.spacing, remediate=a.remediate)
    elif a.bench_cmd == "compare":
        bench.compare([tuple(x.split("=", 1)) for x in a.pairs], a.scenarios, a.name)
    else:
        bench.report(a.id)


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m runner")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    sub.add_parser("validate").set_defaults(fn=cmd_validate)
    r = sub.add_parser("run")
    r.add_argument("scenario", nargs="?")
    r.add_argument("--random", action="store_true")
    r.add_argument("--count", type=int, default=1)
    r.add_argument("--jitter", type=int, default=30, help="max random seconds before injecting")
    r.add_argument("--cooldown", type=int, default=120, help="seconds to wait after recovery")
    r.add_argument("--observe", type=int, default=None, help="seconds to keep the fault (default: the scenario's own)")
    r.set_defaults(fn=cmd_run)
    h = sub.add_parser("history")
    h.add_argument("--n", type=int, default=10)
    h.set_defaults(fn=cmd_history)
    e = sub.add_parser("eval")
    e.add_argument("--runs", type=int, default=10)
    e.add_argument("--seed", type=int, default=1)
    e.add_argument("--spacing", type=int, default=780, help="seconds between a run's recovery and the next run")
    e.add_argument("--observe", type=int, default=300, help="seconds each fault lasts")
    e.add_argument("--page-after", type=int, default=45, help="seconds after injection before the alert fires")
    e.set_defaults(fn=cmd_eval)
    er = sub.add_parser("eval-report")
    er.add_argument("--n", type=int, default=50)
    er.add_argument("--prompt", help="only results for this prompt version")
    er.set_defaults(fn=cmd_eval_report)
    de = sub.add_parser("detect-eval", help="grade a detector's alert windows (JSON) against the answer key")
    de.add_argument("file")
    de.set_defaults(fn=cmd_detect_eval)
    ie = sub.add_parser("incident-eval", help="grade the correlator's incidents (JSON) against the answer key")
    ie.add_argument("file")
    ie.set_defaults(fn=lambda args: __import__("runner.detect_eval", fromlist=["x"]).evaluate_incidents_file(args.file))
    sub.add_parser("cleanup").set_defaults(fn=cmd_cleanup)
    bn = sub.add_parser("bench", help="step 9.2: SRE-Bench (new | run | report)")
    bsub = bn.add_subparsers(dest="bench_cmd", required=True)
    b1 = bsub.add_parser("new")
    b1.add_argument("--per-scenario", type=int, default=3)
    b1.add_argument("--seed", type=int, default=7)
    b1.add_argument("scenarios", nargs="*", help="default: every paging scenario (9.3 uses a subset)")
    b2 = bsub.add_parser("run")
    b2.add_argument("id")
    b2.add_argument("--max-runs", type=int, default=12)
    b2.add_argument("--spacing", type=int, default=780)
    b2.add_argument("--remediate", choices=["observe", "approve", "auto"])
    b3 = bsub.add_parser("report")
    b3.add_argument("id")
    b4 = bsub.add_parser("compare", help="step 9.3: agent versions on the same scenarios")
    b4.add_argument("pairs", nargs="+", help="label=bench_id, in order (v1 first)")
    b4.add_argument("--scenarios", nargs="*")
    b4.add_argument("--name", default="ablation")
    bn.set_defaults(fn=cmd_bench)
    rs = sub.add_parser("rescore", help="re-apply the current fingerprint to a saved repro batch")
    rs.add_argument("file")
    rs.set_defaults(fn=lambda a: __import__("runner.repro", fromlist=["x"]).rescore(__import__("pathlib").Path(a.file)))
    rp = sub.add_parser("repro", help="step 9.1: run scenarios N times and compare impact fingerprints (no agent)")
    rp.add_argument("scenarios", nargs="*", help="default: all")
    rp.add_argument("--runs", type=int, default=2)
    rp.add_argument("--cooldown", type=int, default=120)
    rp.set_defaults(fn=lambda a: __import__("runner.repro", fromlist=["x"]).repro(a.scenarios or list(SCENARIOS),
                                                                                   a.runs, a.cooldown))
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
