"""Blameless postmortems (step 8.4, ADR-0035): facts from records, words from the LLM, never the other way round.

    facts(decision, investigation)  → every time, number and action, read from what was RECORDED
                                      (the agent's report + trail, the guard's decision, the health checks)
    narrative(facts, llm)           → summary, root cause, went well / badly, action items, written by the LLM
                                      from the facts only (one call); a plain template if the LLM fails
    render(facts, narrative)        → Markdown; the timeline and impact tables come from the facts, so the
                                      model can't invent a time or a percentage

Blameless: the review is about systems and decisions given what was known at the time, not about who.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from pagerless.llm import Message

STATUS = {"done": "resolved", "reverted": "fix reverted (still open)", "failed": "unresolved: a human must act",
          "escalated": "handed to a human"}

SYSTEM = """You write blameless incident postmortems for a small online shop run on Kubernetes.
Use ONLY the facts given as JSON. Never invent times, numbers, people or causes that aren't in the facts;
if something is unknown, say so. How long customers were affected is ONLY `customer_impact`
(measured); `pagerless_paged_to_done_s` is how long Pagerless took from its page to the end of its action,
NOT how long the errors lasted. Blameless: describe what systems did and why decisions made sense with
what was known then. Never blame a person or name one. Short, plain sentences.
Action items must be concrete and owned by a system or a team (e.g. "release pipeline", "Pagerless guard")."""

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "2-3 sentences: what happened, impact, how it ended"},
        "root_cause": {"type": "string", "description": "the cause as diagnosed, and how sure we are"},
        "went_well": {"type": "array", "items": {"type": "string"}},
        "went_badly": {"type": "array", "items": {"type": "string"}},
        "action_items": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "root_cause", "went_well", "went_badly", "action_items"],
}


def _plus(iso: str, seconds: float) -> str:
    return (datetime.fromisoformat(iso) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def impact_window(around: str, until: str, threshold: float = 0.01) -> dict | None:
    """When did CUSTOMERS see errors? From Prometheus, not from Pagerless's own timestamps: the gateway's
    5xx ratio (1-minute rates, 15 s steps) from 30 min before the page to 10 min after the end. The impact
    is the run of points above `threshold` that overlaps the page. ±1 min: rates average over a minute."""
    from pagerless.detectors.prom import range_query
    t0 = datetime.fromisoformat(around).timestamp()
    t1 = datetime.fromisoformat(until).timestamp()
    # `or vector(0)`: with no 5xx at all the error series doesn't EXIST, so the ratio would have gaps exactly
    # where things were fine, and "the nearest point" would be the nearest error (journal 033, same as 023).
    q = ('(sum(rate(http_requests_total{app="gateway",status=~"5.."}[1m])) or vector(0)) / '
         'sum(rate(http_requests_total{app="gateway"}[1m]))')
    pts = range_query(q, t0 - 1800, t1 + 600, step=15)
    if not pts:
        return None
    # Anchor: the point at the page; if customers saw no errors then (e.g. the ACTION caused them), the
    # first bad point after it, up to 2 min after the end. No bad point at all → no measurable impact.
    ts = [t for t, _ in pts]
    i = min(range(len(ts)), key=lambda k: abs(ts[k] - t0))
    if abs(ts[i] - t0) > 60:                                   # no data around the page: can't say
        return None
    if pts[i][1] <= threshold:
        later = [k for k in range(i, len(pts)) if ts[k] <= t1 + 120 and pts[k][1] > threshold]
        if not later:                                           # measured, and nothing above the threshold
            return {"errors_started": None, "errors_ended": None, "minutes": 0.0,
                    "peak_error_ratio": round(max(v for t, v in pts if t0 - 60 <= t <= t1 + 120), 3),
                    "precision": "±1 min (1-minute rates)"}
        i = later[0]
    lo = i
    while lo > 0 and pts[lo - 1][1] > threshold:
        lo -= 1
    hi = i
    while hi + 1 < len(pts) and pts[hi + 1][1] > threshold:
        hi += 1
    start, end = pts[lo][0], pts[hi][0]
    iso = lambda t: datetime.fromtimestamp(t).astimezone(datetime.fromisoformat(around).tzinfo).isoformat(timespec="seconds")  # noqa: E731
    return {"errors_started": iso(start), "errors_ended": iso(end), "minutes": round((end - start) / 60, 1),
            "peak_error_ratio": round(max(v for _, v in pts[lo:hi + 1]), 3), "precision": "±1 min (1-minute rates)"}


def facts(decision: dict, investigation: dict | None, impact_from=None) -> dict[str, Any]:
    """impact_from(paged_at, ended_at) → the customer-impact window (default: none; the CLI passes Prometheus)."""
    inv = investigation or {}
    rep = inv.get("report") or {}
    res = decision.get("result") or {}
    ver = res.get("verify") or {}
    undo = res.get("undo") or {}
    tl: list[dict] = []
    if inv.get("started_at"):
        tl.append({"t": inv["started_at"], "event": f"Pagerless paged: {inv.get('alert')}"})
        if rep:
            tl.append({"t": _plus(inv["started_at"], inv.get("duration_s") or 0),
                       "event": f"diagnosis: {rep.get('fault_type')} → {rep.get('root_cause_service')} "
                                f"({rep.get('root_cause_component')}), confidence {rep.get('confidence')}, "
                                f"after {len(inv.get('steps', []))} tool calls"})
    tl.append({"t": decision["at"], "event": f"remediation requested: {decision['action']} {decision['target']} "
                                            f"{json.dumps(decision.get('args') or {})} (mode {decision['mode']}, "
                                            f"risk rules: {decision.get('needs')})"})
    if any(r.startswith("approved by") for r in decision.get("reasons", [])):
        tl.append({"t": res.get("at") or decision.get("ended"), "event": "approved by a human"})
    if res.get("at") and decision["outcome"] in ("done", "reverted"):
        before, after = res.get("before") or {}, res.get("after") or {}
        key = "replicas" if decision["action"] == "scale" else "image"
        tl.append({"t": res["at"], "event": f"{decision['action']} applied: {key} {before.get(key)} → {after.get(key)}"})
    if ver:
        checked = decision.get("ended") or (_plus(res["at"], 60) if res.get("at") else None)   # old records: ≈ +60 s settle
        tl.append({"t": checked, "event": f"health checked: {'; '.join(ver.get('why', []))} → {ver.get('verdict')}"})
    if undo:
        tl.append({"t": undo.get("at"), "event": "change undone automatically: "
                                                 f"{(undo.get('after') or {}).get('image') or undo.get('notes')}"})
    if decision["outcome"] in ("failed", "escalated", "refused"):
        tl.append({"t": decision.get("ended"), "event": f"handed to a human: {decision['reasons'][-1]}"})
    tl = sorted((e for e in tl if e["t"]), key=lambda e: e["t"])
    start, end = (tl[0]["t"], tl[-1]["t"]) if tl else (decision["at"], decision.get("ended") or decision["at"])
    window = None
    if impact_from is not None:
        try:
            window = impact_from(start, end)
        except Exception:  # noqa: BLE001 - Prometheus down: the postmortem says "unknown"
            window = None
    if window and window["errors_started"]:
        tl = sorted(tl + [{"t": window["errors_started"], "event": f"customers start seeing errors (gateway 5xx > 1 %, {window['precision']})"},
                          {"t": window["errors_ended"], "event": "last minute with gateway 5xx > 1 %"}], key=lambda e: e["t"])
    return {
        "id": decision["id"], "status": STATUS.get(decision["outcome"], decision["outcome"]),
        "alert": inv.get("alert") or decision.get("why", "").split(" → ")[0],
        "started": tl[0]["t"] if tl else start, "ended": tl[-1]["t"] if tl else end,
        "pagerless_paged_to_done_s": int((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()),
        "customer_impact": window or "unknown (no metrics window)",
        "diagnosis": {k: rep.get(k) for k in ("fault_type", "root_cause_service", "root_cause_component",
                                              "confidence", "summary", "evidence", "ruled_out")} if rep else None,
        "investigation": {"tool_calls": len(inv.get("steps", [])), "model_calls": inv.get("model_calls"),
                          "duration_s": inv.get("duration_s")} if inv else None,
        "action": {"action": decision["action"], "target": decision["target"], "args": decision.get("args"),
                   "plan": (decision.get("plan") or {}).get("notes", []), "guard": decision.get("reasons", [])},
        "impact": {"before_action": ver.get("before"), "after_action": ver.get("after")} if ver else None,
        "timeline": tl,
        "report_file": decision.get("ref") or None,
    }


def narrative(f: dict, llm=None) -> dict:
    """One LLM call, facts in, prose out. Falls back to a template: a postmortem must exist even without quota."""
    if llm is not None:
        try:
            r = llm.complete([Message.user("Facts of the incident:\n" + json.dumps(f, indent=1, default=str))],
                             system=SYSTEM, response_schema=SCHEMA, max_output_tokens=1500)
            out = r.json()
            if all(k in out for k in SCHEMA["required"]):
                out["written_by"] = f"LLM ({getattr(r, 'model', '?')}) from recorded facts"
                return out
        except Exception as e:  # noqa: BLE001 - the template below is the fallback for ANY failure
            f.setdefault("notes", []).append(f"narrative LLM failed: {type(e).__name__}")
    d, a = f.get("diagnosis") or {}, f["action"]
    return {
        "summary": f"Alert \"{f['alert']}\". Pagerless diagnosed {d.get('fault_type')} in {d.get('root_cause_service')} "
                   f"and the remediation ({a['action']} {a['target']}) ended as: {f['status']}.",
        "root_cause": d.get("summary") or "not diagnosed",
        "went_well": [], "went_badly": [], "action_items": ["review this incident (no narrative was generated)"],
        "written_by": "template (no LLM)",
    }


def render(f: dict, n: dict) -> str:
    d = f.get("diagnosis") or {}
    lines = [f"# Postmortem: {f['alert']}", "",
             f"**Incident** `{f['id']}` · **Status:** {f['status']} · " + (
                 (f"**Customers saw errors** {ci['errors_started'][11:19]}–{ci['errors_ended'][11:19]} UTC "
                  f"(~{ci['minutes']} min, peak {ci['peak_error_ratio']:.0%}, {ci['precision']})" if ci["errors_started"]
                  else f"**Customers saw no errors** (gateway 5xx ≤ 1 %, peak {ci['peak_error_ratio']:.1%})")
                 if isinstance(ci := f["customer_impact"], dict) else "**Customer impact window:** unknown") +
             f" · **Pagerless: {'paged' if f['investigation'] else 'request'} → done** {f['pagerless_paged_to_done_s']} s"
             " · *Blameless: about systems, not people.*", "",
             "## Summary", n["summary"], ""]
    imp = f.get("impact")
    if imp:
        b, a = imp.get("before_action") or {}, imp.get("after_action") or {}
        lines += ["## Impact (gateway, 60 s windows)", "| | Requests/s | Errors | p95 |", "|---|---|---|---|",
                  f"| Before the action | {b.get('rps')} | {b.get('error_ratio', 0):.1%} | {b.get('p95_s')} s |",
                  f"| After the action | {a.get('rps')} | {a.get('error_ratio', 0):.1%} | {a.get('p95_s')} s |", ""]
    lines += ["## Timeline (UTC)", "| Time | What happened |", "|---|---|"]
    lines += [f"| {e['t'][11:19]} | {e['event']} |" for e in f["timeline"]]
    lines += ["", "## Root cause", n["root_cause"], ""]
    if d.get("evidence"):
        lines += ["Evidence the agent used:"] + [f"- {x}" for x in d["evidence"]] + [""]
    a = f["action"]
    lines += ["## What Pagerless did", f"`{a['action']} {a['target']} {json.dumps(a['args'] or {})}`", ""]
    lines += [f"- plan: {x.removeprefix('plan: ')}" for x in a["plan"]] + [f"- guard: {x}" for x in a["guard"]] + [""]
    for title, key in (("What went well", "went_well"), ("What went badly", "went_badly"), ("Action items", "action_items")):
        lines += [f"## {title}"] + ([f"- {x}" for x in n[key]] or ["- (none recorded)"]) + [""]
    lines += ["---", f"*Facts, times and numbers from Pagerless's records; prose by {n['written_by']}. "
                     + (f"Investigation: `{f['report_file']}`.*" if f['report_file'] else "No investigation behind this action.*")]
    return "\n".join(lines) + "\n"


def kb_text(f: dict, n: dict) -> str:
    """The short version that goes into the knowledge base (step 7.2), labelled as a past incident's review."""
    d = f.get("diagnosis") or {}
    return (f"Postmortem ({f['started'][:16]}): alert \"{f['alert']}\". Diagnosis: {d.get('fault_type')} in "
            f"{d.get('root_cause_service')} ({d.get('root_cause_component')}). Action: {f['action']['action']} "
            f"{f['action']['target']} → {f['status']}.\nSummary: {n['summary']}\nRoot cause: {n['root_cause']}\n"
            f"Lessons: " + "; ".join(n["went_badly"] + n["action_items"])[:900])
