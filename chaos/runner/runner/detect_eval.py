"""Grade a detector's alerts against the answer key (step 6.2). Grader side: the detector only writes
its alert windows to a file; this module (which may read sre_bench) compares them with the truth.

Input file (JSON), written by `python -m pagerless.detectors iforest ... --out <file>`:
  {"detector": "iforest", "range": [start, end], "windows": [[start, end], ...]}    (unix seconds)

A fault's TRUE window = [injected_at, fault_removed_at + grace] (the shop needs a moment to recover;
alerts during recovery are not false alarms).
  precision = alert windows overlapping a true window / all alert windows   ("when it pages, is it real?")
  recall    = faults with ≥ 1 overlapping alert / all faults in the range    ("does it catch faults?")
  MTTD      = first overlapping alert - injected_at                          (mean time to detect)
Recall per fault type, because some faults barely touch the metrics (pod kills, catalog CPU stress).
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone

from runner import store

GRACE_S = 120.0


def truth_windows(start: float, end: float) -> list[dict]:
    with store.ground_truth_collection() as gt:
        docs = list(gt.find({"timeline.injected_at": {"$gte": datetime.fromtimestamp(start, tz=timezone.utc),
                                                      "$lte": datetime.fromtimestamp(end, tz=timezone.utc)}}))
    out = []
    for d in docs:
        tl = d["timeline"]
        inj = tl["injected_at"].replace(tzinfo=timezone.utc).timestamp()
        off = (tl.get("fault_removed_at") or tl.get("recovered_at") or tl["injected_at"])
        off = off.replace(tzinfo=timezone.utc).timestamp()
        out.append({"run_id": d["run_id"], "scenario": d["scenario"], "fault_type": d["ground_truth"]["fault_type"],
                    "start": inj, "end": off + GRACE_S})
    return sorted(out, key=lambda w: w["start"])


def overlaps(a0: float, a1: float, b0: float, b1: float) -> bool:
    return a0 <= b1 and b0 <= a1


def grade(alerts: list[list[float]], truths: list[dict]) -> dict:
    tp_alerts = [w for w in alerts if any(overlaps(w[0], w[1], t["start"], t["end"]) for t in truths)]
    caught, mttd = {}, {}
    for t in truths:
        hits = [w for w in alerts if overlaps(w[0], w[1], t["start"], t["end"])]
        caught[t["run_id"]] = bool(hits)
        if hits:
            mttd[t["run_id"]] = max(0.0, min(w[0] for w in hits) - t["start"])
    by_type: dict[str, list[bool]] = defaultdict(list)
    for t in truths:
        by_type[t["fault_type"]].append(caught[t["run_id"]])
    return {
        "alerts": len(alerts), "true_alerts": len(tp_alerts), "faults": len(truths), "caught": sum(caught.values()),
        "precision": len(tp_alerts) / len(alerts) if alerts else None,
        "recall": sum(caught.values()) / len(truths) if truths else None,
        "mttd_median_s": sorted(mttd.values())[len(mttd) // 2] if mttd else None,
        "recall_by_type": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_type.items())},
        "missed": [t["scenario"] for t in truths if not caught[t["run_id"]]],
    }


def evaluate_file(path: str, log=print) -> dict:
    d = json.load(open(path))
    truths = truth_windows(*d["range"])
    g = grade(d["windows"], truths)
    pct = lambda x: "-" if x is None else f"{100 * x:.0f}%"
    log(f"📊 {d.get('detector', '?')}: {g['alerts']} alert windows, {g['true_alerts']} during a fault → precision {pct(g['precision'])}; "
        f"caught {g['caught']}/{g['faults']} faults → recall {pct(g['recall'])}; median time to detect {g['mttd_median_s']} s")
    log(f"   recall by fault type: {g['recall_by_type']}")
    if g["missed"]:
        log(f"   missed: {g['missed']}")
    return g


def grade_incidents(incidents: list[dict], truths: list[dict]) -> dict:
    """Correlator output (step 6.4): per fault, how many incidents overlap it (ideal 1) and whether the
    top suspect is the answer key's root-cause service; incidents overlapping no fault are false."""
    per_fault, top_right = [], 0
    for t in truths:
        hits = [i for i in incidents if overlaps(i["start"], i["end"], t["start"], t["end"])]
        per_fault.append(len(hits))
        if hits and hits[0]["top_service"] == t["root_cause_service"]:
            top_right += 1
    false = [i for i in incidents if not any(overlaps(i["start"], i["end"], t["start"], t["end"]) for t in truths)]
    return {"faults": len(truths), "incidents": len(incidents), "false_incidents": len(false),
            "detected": sum(n > 0 for n in per_fault), "split": sum(n > 1 for n in per_fault),
            "top_suspect_right": top_right, "alerts_total": sum(i["alerts"] for i in incidents)}


def evaluate_incidents_file(path: str, log=print) -> dict:
    d = json.load(open(path))
    truths = truth_windows(*d["range"])
    for t in truths:
        with store.ground_truth_collection() as gt:
            t["root_cause_service"] = gt.find_one({"run_id": t["run_id"]})["ground_truth"]["root_cause_service"]
    g = grade_incidents(d["incidents"], truths)
    log(f"📊 correlator: {g['alerts_total']} alerts → {g['incidents']} incidents; faults detected {g['detected']}/{g['faults']}, "
        f"split into >1 incident {g['split']}, false incidents {g['false_incidents']}; "
        f"top suspect = root-cause service {g['top_suspect_right']}/{g['faults']}")
    for t in truths:
        hits = [i for i in d["incidents"] if overlaps(i["start"], i["end"], t["start"], t["end"])]
        got = hits[0]["top_service"] if hits else "—"
        log(f"   {'✅' if got == t['root_cause_service'] else '❌'} {t['scenario']:<26} truth {t['root_cause_service']:<8} "
            f"top suspect {got:<8} incidents {len(hits)}  {hits[0]['suspects'][:3] if hits else ''}")
    return g
