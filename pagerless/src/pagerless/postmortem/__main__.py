"""    uv run python -m pagerless.postmortem list                 # remediation decisions that ended an incident
    uv run python -m pagerless.postmortem write <decision-id>  # (re)write its postmortem (1 LLM call) + KB
    uv run python -m pagerless.postmortem write <id> --no-llm --no-kb [--report reports/<investigation>.json]
"""

import argparse
import json
import sys

from pagerless.postmortem import OUT, write
from pagerless.remediate.guard import AUDIT, ENDINGS


def _decisions() -> dict[str, dict]:
    last: dict[str, dict] = {}
    if AUDIT.exists():
        for line in AUDIT.read_text().splitlines():
            d = json.loads(line)
            last[d["id"]] = d                     # a decision is logged at each outcome: keep the latest
    return last


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m pagerless.postmortem")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    w = sub.add_parser("write")
    w.add_argument("id")
    w.add_argument("--no-llm", action="store_true")
    w.add_argument("--no-kb", action="store_true")
    w.add_argument("--report", help="link an investigation report by hand (decisions before step 8.4 have none)")
    a = p.parse_args()
    ds = _decisions()
    if a.cmd == "list":
        for d in ds.values():
            if d["outcome"] in ENDINGS:
                done = any(OUT.glob(f"*-{d['id']}.md"))
                print(f"{d.get('ended') or d['at']}  [{d['id']}] {d['outcome']:8} {d['action']} {d['target']}"
                      f"  {'📝' if done else '  '} {'(linked report)' if d.get('ref') else ''}")
        return
    if a.id not in ds:
        sys.exit(f"no decision {a.id} in {AUDIT}")
    llm = None
    if not a.no_llm:
        from pagerless.llm import from_env
        llm = from_env()
    d = ds[a.id] | ({"ref": a.report} if a.report else {})
    write(d, llm, to_kb=not a.no_kb)


if __name__ == "__main__":
    main()
