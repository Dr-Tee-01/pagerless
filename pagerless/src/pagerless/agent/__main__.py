"""Run one investigation against the live cluster (step 4.3). From `pagerless/`:

  uv run python -m pagerless.agent "gateway 5xx rate above 1% for 2 minutes"
  uv run python -m pagerless.agent --max-steps 6 "catalog p95 latency above 1 s"

Spends free-tier LLM quota (~5-12 requests per investigation). The report is printed and saved to
pagerless/reports/<time>.json (git-ignored).
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from pagerless.agent.investigate import investigate
from pagerless.llm import from_env
from pagerless.tools.registry import Toolbox

REPORTS = Path(__file__).resolve().parents[3] / "reports"


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m pagerless.agent")
    p.add_argument("alert", help="what fired, in plain words")
    p.add_argument("--max-steps", type=int, default=10)
    p.add_argument("--out", help="write the investigation (report + trail) as JSON to this path (used by the eval)")
    p.add_argument("--live", action="store_true", help="publish each step to Redis for the live page (python -m pagerless.ui)")
    p.add_argument("--remediate", choices=["observe", "approve", "auto"],
                   help="step 8.3: after the report, propose an action (playbook) and send it through the guard")
    args = p.parse_args()

    llm = from_env(log=lambda m: print(f"   ⚠️ {m}"))
    print(f"🔎 investigating with {llm.name}\n   alert: {args.alert}")
    events = None
    if args.live:
        from pagerless.ui.live import Publisher
        events = Publisher()
        print("   📡 live: open http://127.0.0.1:8012 (python -m pagerless.ui)")
    inv = investigate(llm, Toolbox.for_agent(), args.alert, max_steps=args.max_steps, events=events)

    print(f"\n⏹  {inv.stop_reason or 'stopped'} after {len(inv.steps)} tool calls, {inv.model_calls} model calls, "
          f"{inv.duration_s}s; tokens in={inv.input_tokens} out={inv.output_tokens} thinking={inv.thinking_tokens}; "
          f"models {inv.models}")
    if inv.report:
        r = inv.report
        print(f"\n📋 {r['fault_type']} → {r['root_cause_service']}  ({r['root_cause_component']})  confidence {r['confidence']}")
        print(f"   {r['summary']}")
        for e in r.get("evidence", []):
            print(f"   • {e}")
        for x in r.get("ruled_out", []):
            print(f"   ✗ {x}")
        print(f"   fix: {r['suggested_fix']}")
    REPORTS.mkdir(exist_ok=True)
    path = Path(args.out) if args.out else REPORTS / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(inv.to_dict(), indent=1, default=str))      # saved FIRST: the guard links to it
    if args.remediate and inv.report:
        from pagerless.postmortem import on_end
        from pagerless.remediate.__main__ import _show_decision
        from pagerless.remediate.closed_loop import act_on
        print(f"\n🛠  remediation ({args.remediate} mode):")
        d = act_on(inv.report, args.alert, args.remediate, notify=events, ref=str(path.resolve()), on_end=on_end)
        _show_decision(d)
        path.write_text(json.dumps(inv.to_dict() | {"remediation": d.to_dict()}, indent=1, default=str))
    print(f"\n💾 {path}")


if __name__ == "__main__":
    main()
