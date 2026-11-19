"""Postmortems (step 8.4): written when a remediation ends, stored as Markdown, fed back into the knowledge base.

    on_end(decision)   the guard's hook: build facts → narrative (1 LLM call) → reports/postmortems/*.md → KB
    write(decision)    the same, callable from the CLI (`python -m pagerless.postmortem write <id>`)
"""

from __future__ import annotations

import json
from pathlib import Path

from pagerless.postmortem.build import facts, impact_window, kb_text, narrative, render

OUT = Path(__file__).resolve().parents[3] / "reports" / "postmortems"     # git-ignored, like every report


def write(decision: dict, llm=None, to_kb: bool = True, out: Path = OUT, log=print, impact_from=impact_window) -> Path:
    inv = None
    if decision.get("ref") and Path(decision["ref"]).exists():
        inv = json.loads(Path(decision["ref"]).read_text())
    f = facts(decision, inv, impact_from)
    n = narrative(f, llm)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{f['started'][:16].replace(':', '').replace('-', '')}-{f['id']}.md"
    path.write_text(render(f, n))
    log(f"   📝 postmortem: {path}")
    if to_kb and inv is None:
        log("   (no investigation behind this action: kept out of the knowledge base, which learns from incidents)")
    elif to_kb:
        try:
            from pagerless.kb.store import add_postmortem
            log(f"   📚 added to the knowledge base: {add_postmortem(f['id'], f['alert'], kb_text(f, n))}")
        except Exception as e:  # noqa: BLE001 - Mongo/embeddings down: the file still exists
            log(f"   ⚠️ not added to the knowledge base: {type(e).__name__}: {e}")
    return path


def on_end(decision: dict) -> None:
    try:
        from pagerless.llm import from_env
        llm = from_env()
    except Exception:  # noqa: BLE001 - no key / no quota: template narrative
        llm = None
    write(decision, llm)
