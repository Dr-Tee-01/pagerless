"""The seasonal baseline on synthetic days (no cluster needed)."""

import math
import random

from pagerless.detectors.baseline import SeasonalBaseline, Signal, alert_windows, backtest, static_alerts

DAY = 600.0
T0 = 1_795_000_000 - 1_795_000_000 % DAY          # a simulated midnight
LAT = Signal("p95", "-", direction="up", abs_floor=0.02, unit="s")
RPS = Signal("rps", "-", direction="down", rel_floor=0.15, abs_floor=0.5, unit="req/s")


def day_level(t: float) -> float:
    """0 at night .. 1 at the evening peak, like the shoppers' curve."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * ((t - T0) % DAY) / DAY)


def series(days: int, f, noise: float, seed: int = 1, step: float = 30.0) -> list[tuple[float, float]]:
    rng = random.Random(seed)
    return [(T0 + i * step, f(T0 + i * step) * (1 + rng.uniform(-noise, noise))) for i in range(int(days * DAY / step))]


def latency(t: float) -> float:
    return 0.02 + 0.04 * day_level(t)               # 20 ms at night, 60 ms at the peak


def rps(t: float) -> float:
    return 1.5 + 13 * day_level(t)                  # 1.5 req/s at night, 14.5 at the peak


def test_normal_days_raise_nothing():
    scores = backtest(series(10, latency, 0.15), LAT)
    assert len(scores) > 100 and not any(s.alert for s in scores)


def test_injected_latency_is_flagged_quickly():
    pts = series(9, latency, 0.15)
    start = T0 + 8 * DAY + 200                       # day 9, 200 s in: +300 ms for 4 minutes
    pts = [(t, v + 0.3) if start <= t < start + 240 else (t, v) for t, v in pts]
    wins = alert_windows(backtest(pts, LAT))
    assert len(wins) == 1
    w0, w1, z = wins[0]
    assert start <= w0 <= start + 60 and w1 < start + 300 and z > 10   # within 2 points, ends with it


def test_quiet_nights_are_normal_but_a_static_line_fires_every_night():
    pts = series(9, rps, 0.1)
    judged = [p for p in pts if p[0] >= T0 + 6 * DAY]
    assert not any(s.alert for s in backtest(pts, RPS))
    nights = static_alerts(judged, threshold=5.0, direction="down")      # "page me if traffic < 5 req/s"
    assert {int((t - T0) // DAY) for t in nights} == {6, 7, 8}          # ...fires on every simulated night


def test_a_real_traffic_drop_is_flagged():
    pts = series(9, rps, 0.1)
    start = T0 + 8 * DAY + 270                       # at the busiest time, traffic falls to a third
    pts = [(t, v / 3) if start <= t < start + 180 else (t, v) for t, v in pts]
    assert alert_windows(backtest(pts, RPS))


def test_an_old_incident_in_the_history_does_not_blind_it():
    pts = series(9, latency, 0.15)
    old = T0 + 4 * DAY + 200                         # the same slot, four days earlier: +300 ms
    new = T0 + 8 * DAY + 200
    pts = [(t, v + 0.3) if (old <= t < old + 240 or new <= t < new + 240) else (t, v) for t, v in pts]
    later = [w for w in alert_windows(backtest(pts, LAT)) if w[0] >= T0 + 7 * DAY]
    assert len(later) == 1                           # the median ignores one bad day in six


def test_one_spike_is_not_an_incident():
    pts = series(9, latency, 0.15)
    spike = T0 + 8 * DAY + 300
    pts = [(t, 0.5) if t == spike else (t, v) for t, v in pts]
    scores = backtest(pts, LAT)
    assert any(s.anomalous for s in scores) and not any(s.alert for s in scores)   # 1 of 3 isn't 2 of 3


def test_nothing_is_judged_without_three_earlier_days():
    assert backtest(series(3, latency, 0.15), LAT) == []
    assert SeasonalBaseline().slot(T0 + DAY - 1) == 19
