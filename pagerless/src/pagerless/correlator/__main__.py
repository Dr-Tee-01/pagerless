"""Run every detector over a time range and correlate their alerts into incidents (step 6.4).

    uv run python -m pagerless.correlator run --from 2026-11-18T16:00 --to 2026-11-18T16:45
    uv run python -m pagerless.correlator run --from … --to … --out incidents.json   # grade: runner incident-eval

Detectors: 6.1 baseline (all signals), 6.2 Isolation Forest (trained on the 8 h before), 6.3 log patterns
(30-minute chunks, each trained on the hour before it). Alerts are replayed in time order through the
Redis-backed correlator. Needs local Redis (docker compose up -d redis). Times are UTC.
"""

import argparse
import json
from datetime import datetime, timezone

from pagerless.correlator.alerts import from_baseline, from_iforest, from_logs
from pagerless.correlator.correlate import Correlator
from pagerless.correlator.topology import OWNER
from pagerless.detectors.baseline import SeasonalBaseline, backtest
from pagerless.detectors.prom import range_query
from pagerless.detectors.signals import SIGNALS


def ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


def hm(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%H:%M:%S")


def collect_alerts(start: float, end: float, log=print) -> list:
    from pagerless.detectors.iforest import IForestDetector, load_features
    from pagerless.detectors.logpatterns import collect, detect, miner

    alerts = []
    det = SeasonalBaseline()
    for sig in SIGNALS:
        points = range_query(sig.promql, start - det.history_cycles * det.period_s, end)
        alerts += from_baseline(sig.name, [s for s in backtest(points, sig) if s.t >= start])
    n_base = len(alerts)
    _, X_tr, names = load_features(start - 8 * 3600, start)
    t_te, X_te, _ = load_features(start, end)
    forest = IForestDetector().fit(X_tr)
    alerts += from_iforest(t_te, forest.alerts(X_te), X_te, forest, names)
    n_forest = len(alerts) - n_base
    drain, chunk = miner(), 1800.0
    t = start
    while t < end:
        t1 = min(t + chunk, end)
        alerts += from_logs(detect(collect(t - 3600, t, drain), collect(t, t1, drain), 60))
        t = t1
    log(f"alerts: baseline {n_base}, iforest {n_forest}, logs {len(alerts) - n_base - n_forest} → {len(alerts)} total")
    return sorted(alerts, key=lambda a: a.t)


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m pagerless.correlator")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--from", dest="start", required=True)
    r.add_argument("--to", dest="end", required=True)
    r.add_argument("--out")
    a = ap.parse_args()

    start, end = ts(a.start), ts(a.end)
    alerts = collect_alerts(start, end)
    corr = Correlator()
    for al in alerts:
        corr.ingest(al)
    incidents = corr.incidents()
    print(f"{len(alerts)} alerts → {len(incidents)} incidents ({hm(start)}–{hm(end)} UTC)")
    out = []
    for inc in incidents:
        by_source = {s: sum(x.source == s for x in inc.alerts) for s in ("baseline", "iforest", "logs")}
        top = ", ".join(f"{s} {v:.1f}" for s, v in inc.suspects[:3])
        print(f"\n🔥 incident {inc.id}: {hm(inc.start)}–{hm(inc.end)}  {len(inc.alerts)} alerts {by_source}")
        print(f"   suspects: {top}")
        for x in inc.alerts[:3]:
            print(f"   · {hm(x.t)} {x.source:<8} {x.service:<8} {x.what[:110]}")
        top_service = inc.suspects[0][0] if inc.suspects else None
        out.append({"id": inc.id, "start": inc.start, "end": inc.end, "alerts": len(inc.alerts),
                    "suspects": inc.suspects[:5], "top_service": OWNER.get(top_service, top_service)})
    corr.clear()
    if a.out:
        json.dump({"detector": "correlator", "range": [start, end], "incidents": out,
                   "windows": [[i["start"], i["end"]] for i in out]}, open(a.out, "w"))
        print(f"\nwrote {a.out}")


if __name__ == "__main__":
    main()
