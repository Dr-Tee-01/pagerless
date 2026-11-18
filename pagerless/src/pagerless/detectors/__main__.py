"""Backtest the seasonal baseline against Prometheus history, next to a static threshold.

    uv run python -m pagerless.detectors backtest --from 2026-11-18T15:35 --to 2026-11-18T16:50
    uv run python -m pagerless.detectors backtest --minutes 90 --signal gateway_p95 --static gateway_p95=0.1
    uv run python -m pagerless.detectors watch                 # live: score the newest point every 30 s
    uv run python -m pagerless.detectors iforest --train 2026-11-17T13:00/2026-11-18T03:00 \
        --test 2026-11-18T03:00/2026-11-18T12:30 --out alerts.json   # 6.2; grade with: runner detect-eval
    uv run python -m pagerless.detectors logs --test 2026-11-18T16:30/2026-11-18T16:45   # 6.3: new / spiking log patterns

The baseline learns each point's "normal" from the days BEFORE it (6 simulated days of 10 min), so the
first 3 days of the range are only history. Times are UTC.
"""

import argparse
import time
from datetime import datetime, timezone

from pagerless.detectors.baseline import SeasonalBaseline, alert_windows, backtest, static_alerts
from pagerless.detectors.prom import range_query
from pagerless.detectors.signals import BY_NAME, SIGNALS

DEFAULT_STATIC = {"gateway_rps": 5.0, "gateway_5xx_ratio": 0.05, "gateway_p95": 0.1, "catalog_p95": 0.1,
                  "cart_p95": 0.1, "orders_p95": 0.3}


def utc(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%H:%M:%S")


def parse_time(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m pagerless.detectors")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backtest")
    b.add_argument("--minutes", type=float, default=90)
    b.add_argument("--from", dest="start")
    b.add_argument("--to", dest="end")
    b.add_argument("--signal", action="append", help="default: all")
    b.add_argument("--static", action="append", default=[], help="name=value, the static threshold to compare")
    b.add_argument("--threshold", type=float, default=4.0)
    w = sub.add_parser("watch")
    w.add_argument("--every", type=float, default=30)
    w.add_argument("--threshold", type=float, default=4.0)
    w.add_argument("--signal", action="append", help="default: all")
    f = sub.add_parser("iforest")
    f.add_argument("--train", required=True, help="START/END (UTC ISO)")
    f.add_argument("--test", required=True, help="START/END (UTC ISO)")
    f.add_argument("--quantile", type=float, default=0.98)
    f.add_argument("--out", help="write the alert windows (JSON) for `runner detect-eval`")
    lg = sub.add_parser("logs")
    lg.add_argument("--test", required=True, help="START/END (UTC ISO)")
    lg.add_argument("--train-minutes", type=float, default=60, help="training = this many minutes before START")
    lg.add_argument("--out", help="write the alert windows (JSON) for `runner detect-eval`")
    a = ap.parse_args()
    if a.cmd == "logs":
        run_logs(a)
        return
    if a.cmd == "iforest":
        run_iforest(a)
        return
    if a.cmd == "watch":
        watch(a)
        return

    end = parse_time(a.end) if a.end else time.time()
    start = parse_time(a.start) if a.start else end - a.minutes * 60
    static = {**DEFAULT_STATIC, **{k: float(v) for k, v in (x.split("=") for x in a.static)}}
    det = SeasonalBaseline(threshold=a.threshold)
    history_start = start - det.history_cycles * det.period_s        # the baseline needs earlier days
    print(f"backtest {utc(start)} → {utc(end)} UTC (history from {utc(history_start)}), "
          f"threshold z {a.threshold}, {det.k} of {det.n} points")
    for sig in [BY_NAME[n] for n in a.signal] if a.signal else SIGNALS:
        points = range_query(sig.promql, history_start, end)
        scores = [s for s in backtest(points, sig, SeasonalBaseline(threshold=a.threshold)) if s.t >= start]
        wins = alert_windows(scores)
        fixed = [t for t in static_alerts([p for p in points if p[0] >= start], static[sig.name],
                                          "down" if sig.direction == "down" else "up")]
        judged = len(scores)
        print(f"\n{sig.name} ({sig.unit}, {sig.direction}): {judged} points judged, "
              f"seasonal alerts {sum(s.alert for s in scores)}, static {'<' if sig.direction == 'down' else '>'}"
              f"{static[sig.name]:g} alerts {len(fixed)}")
        for w0, w1, z in wins:
            print(f"   🚨 {utc(w0)}–{utc(w1)}  worst |z| {z:.1f}")


def run_iforest(a) -> None:
    import json

    from pagerless.detectors.iforest import IForestDetector, load_features, windows

    (tr0, tr1), (te0, te1) = ([parse_time(x) for x in r.split("/")] for r in (a.train, a.test))
    t_train, X_train, names = load_features(tr0, tr1)
    t_test, X_test, _ = load_features(te0, te1)
    det = IForestDetector(quantile=a.quantile).fit(X_train)
    flags = det.alerts(X_test)
    wins = windows(t_test, flags)
    print(f"iforest: {len(names)} features, trained on {len(X_train)} rows ({utc(tr0)}→{utc(tr1)}), "
          f"tested on {len(X_test)} rows ({utc(te0)}→{utc(te1)}); threshold = {a.quantile:.0%} of training scores")
    by_t = {float(t): i for i, t in enumerate(t_test)}
    for w0, w1 in wins:
        hint = ", ".join(f"{n} {z:+.1f}" for n, z in det.explain(X_test[by_t[w0]], names))
        print(f"   🚨 {utc(w0)}–{utc(w1)}  ({(w1 - w0) / 60 + 0.5:.0f} min)  most unusual: {hint}")
    print(f"{len(wins)} alert windows; alerting {flags.mean():.1%} of the test rows")
    if a.out:
        json.dump({"detector": f"iforest q{a.quantile}", "range": [te0, te1], "windows": wins}, open(a.out, "w"))
        print(f"wrote {a.out}")


def run_logs(a) -> None:
    import json

    from pagerless.detectors.logpatterns import collect, detect, miner, windows

    te0, te1 = (parse_time(x) for x in a.test.split("/"))
    tr0 = te0 - a.train_minutes * 60
    drain = miner()                                   # one Drain for both, so templates line up
    train, test = collect(tr0, te0, drain), collect(te0, te1, drain)
    found = detect(train, test, a.train_minutes)
    print(f"logs: trained on {utc(tr0)}→{utc(te0)} ({len(train.counts)} patterns), tested {utc(te0)}→{utc(te1)} "
          f"({len(test.counts)} patterns); {len(found)} findings")
    for f in found[:40]:
        usual = "never seen" if f.kind == "new" else f"usually {f.usual_per_min:.1f}/min"
        print(f"   🚨 {utc(f.minute)} {f.kind:<5} ×{f.count:<5.0f} ({usual})  {f.pattern[:150]}")
    wins = windows(found)
    print(f"{len(wins)} alert windows: " + ", ".join(f"{utc(w0)}–{utc(w1)}" for w0, w1 in wins))
    if a.out:
        json.dump({"detector": "log patterns", "range": [te0, te1], "windows": wins}, open(a.out, "w"))
        print(f"wrote {a.out}")


def watch(a) -> None:
    """Every `every` s: fetch each signal's last 6 days + today, score the newest point, print state
    changes (alert starts / ends). One detector per signal keeps its k-of-n memory between rounds."""
    signals = [BY_NAME[n] for n in a.signal] if a.signal else SIGNALS
    dets = {s.name: SeasonalBaseline(threshold=a.threshold) for s in signals}
    alerting: dict[str, float] = {}
    print(f"watching {', '.join(s.name for s in signals)} every {a.every:g} s (z > {a.threshold}, 2 of 3)", flush=True)
    last_t: dict[str, float] = {}
    while True:
        now = time.time()
        for sig in signals:
            det = dets[sig.name]
            points = range_query(sig.promql, now - (det.history_cycles + 1) * det.period_s, now)
            if not points or points[-1][0] == last_t.get(sig.name):
                continue
            t, v = points[-1]
            last_t[sig.name] = t
            score = det.score(points[:-1], t, v, sig)
            if score is None:
                continue
            if score.alert and sig.name not in alerting:
                alerting[sig.name] = t
                print(f"{utc(t)} 🚨 {sig.name} = {v:.3f} {sig.unit} (normal now ≈ {score.centre:.3f}, z {score.z:.1f})", flush=True)
            elif not score.alert and sig.name in alerting:
                print(f"{utc(t)} ✅ {sig.name} back to normal after {t - alerting.pop(sig.name):.0f} s", flush=True)
        time.sleep(max(1.0, a.every - (time.time() - now)))


if __name__ == "__main__":
    main()
