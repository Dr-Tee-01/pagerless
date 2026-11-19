"""Postmortems (step 8.4): facts from records, prose from the LLM (or a template), the guard's hook. No network."""

import json

import pytest

from pagerless.llm.mock import MockClient
from pagerless.postmortem import write
from pagerless.postmortem.build import facts, narrative, render

INV = {"alert": "gateway 5xx error rate above 5% for the last minute", "started_at": "2026-11-19T05:56:39+00:00",
       "duration_s": 15.2, "model_calls": 8, "steps": [{"step": 1}] * 7,
       "report": {"fault_type": "bad_deploy", "root_cause_service": "catalog", "root_cause_component": "release 0.10.2",
                  "confidence": 1.0, "summary": "0.10.2 raises RuntimeError on product reads.",
                  "evidence": ["catalog logs: RuntimeError", "release 0.10.2 just before"], "ruled_out": []}}
DEC = {"id": "45d3141f", "action": "rollback", "target": "catalog", "args": {}, "mode": "auto", "outcome": "done",
       "needs": "approve", "reasons": ["the rollback target may be …", "approved by human", "verified: gateway errors 21.5% → 0.0%"],
       "plan": {"notes": ["plan: revision 41 (0.10.2) → revision 40 (0.10)"]},
       "result": {"at": "2026-11-19T05:57:11+00:00",
                  "before": {"image": "pagerless/catalog:0.10.2"}, "after": {"image": "pagerless/catalog:0.10"},
                  "verify": {"verdict": "ok", "why": ["gateway errors 21.5% → 0.0%"],
                             "before": {"rps": 14.13, "error_ratio": 0.2154, "p95_s": 0.017},
                             "after": {"rps": 18.24, "error_ratio": 0.0, "p95_s": 0.012}}},
       "why": "gateway 5xx … → diagnosis bad_deploy/catalog", "ref": "", "at": "2026-11-19T05:56:55+00:00",
       "ended": "2026-11-19T05:58:23+00:00"}
NARR = {"summary": "A release broke product reads; it was rolled back and verified.", "root_cause": "release 0.10.2",
        "went_well": ["diagnosis in 16 s"], "went_badly": ["approval took 16 s"], "action_items": ["release pipeline: canary"]}


def test_facts_come_from_records_in_time_order():
    f = facts(DEC, INV)
    times = [e["t"] for e in f["timeline"]]
    assert times == sorted(times) and times[0] == INV["started_at"] and times[-1] == DEC["ended"]
    assert f["pagerless_paged_to_done_s"] == 104 and f["status"] == "resolved"
    assert f["customer_impact"].startswith("unknown")
    events = " | ".join(e["event"] for e in f["timeline"])
    for must in ("paged", "diagnosis: bad_deploy → catalog", "approved by a human", "0.10.2 → pagerless/catalog:0.10",
                 "21.5% → 0.0%"):
        assert must in events


def test_the_llm_writes_prose_but_not_the_numbers():
    llm = MockClient([json.dumps(NARR)])
    f = facts(DEC, INV)
    md = render(f, narrative(f, llm))
    assert "A release broke product reads" in md and "| 05:56:39 |" in md and "| 21.5% |" in md
    assert "Blameless" in md and llm.requests[0].response_schema is not None
    assert "Never blame a person" in llm.requests[0].system


def test_without_an_llm_there_is_still_a_postmortem():
    class Broken:
        def complete(self, *a, **k):
            raise RuntimeError("429 quota")
    f = facts(DEC, INV)
    n = narrative(f, Broken())
    assert n["written_by"] == "template (no LLM)" and "bad_deploy" in n["summary"]
    assert "Timeline" in render(f, n)


def test_write_reads_the_linked_report(tmp_path):
    rep = tmp_path / "inv.json"
    rep.write_text(json.dumps(INV))
    path = write(DEC | {"ref": str(rep)}, llm=None, to_kb=False, out=tmp_path / "pm", log=lambda m: None,
                 impact_from=lambda a, b: {"errors_started": "2026-11-19T05:55:45+00:00", "errors_ended": "2026-11-19T05:57:30+00:00",
                                           "minutes": 1.8, "peak_error_ratio": 0.24, "precision": "±1 min"})
    md = path.read_text()
    assert path.name == "20261119T0555-45d3141f.md" and "diagnosis: bad_deploy" in md      # starts when customers did
    assert "Customers saw errors** 05:55:45–05:57:30" in md and "| 05:55:45 | customers start seeing errors" in md


@pytest.mark.parametrize("outcome,called", [("done", True), ("reverted", True), ("pending", False), ("refused", False)])
def test_the_guard_calls_the_hook_only_when_an_incident_ends(outcome, called):
    from pagerless.remediate.guard import Decision, Guard

    class R:
        def lpush(self, *a): pass
        def ltrim(self, *a): pass
        def register_script(self, s): return None

    seen = []
    g = Guard(None, r=R(), audit=None, on_end=seen.append)
    g._record(Decision("x", "rollback", "catalog", {}, "auto", outcome=outcome), escalate=False)
    assert bool(seen) is called


def test_a_failing_hook_never_changes_the_decision():
    from pagerless.remediate.guard import Decision, Guard

    class R:
        def register_script(self, s): return None

    def boom(rec):
        raise RuntimeError("mongo down")
    g = Guard(None, r=R(), audit=None, on_end=boom)
    assert g._record(Decision("x", "scale", "cart", {}, "auto", outcome="done")).outcome == "done"


def test_the_llm_is_told_which_duration_is_which():
    llm = MockClient([json.dumps(NARR)])
    narrative(facts(DEC, INV), llm)
    assert "NOT how long the errors lasted" in llm.requests[0].system


def test_no_errors_is_said_plainly():
    f = facts(DEC, INV, impact_from=lambda a, b: {"errors_started": None, "errors_ended": None, "minutes": 0.0,
                                                  "peak_error_ratio": 0.002, "precision": "±1 min"})
    md = render(f, narrative(f, None))
    assert "Customers saw no errors" in md and "customers start seeing" not in md


def test_a_manual_action_gets_a_file_but_stays_out_of_the_knowledge_base(tmp_path, monkeypatch):
    import pagerless.kb.store as store
    added = []
    monkeypatch.setattr(store, "add_postmortem", lambda *a: added.append(a) or "x")
    scale = DEC | {"action": "scale", "target": "gateway", "args": {"replicas": 3}, "ref": "",
                   "result": {"at": "2026-11-19T06:03:43+00:00", "before": {"replicas": 2, "image": "g:0.8"},
                              "after": {"replicas": 3, "image": "g:0.8"}}}
    path = write(scale, llm=None, out=tmp_path, log=lambda m: None, impact_from=lambda a, b: None)
    md = path.read_text()
    assert "replicas 2 → 3" in md and "request → done" in md and added == []
    rep = tmp_path / "inv.json"
    rep.write_text(json.dumps(INV))
    write(DEC | {"ref": str(rep)}, llm=None, out=tmp_path, log=lambda m: None, impact_from=lambda a, b: None)
    assert len(added) == 1                                                  # a real incident: into the KB
