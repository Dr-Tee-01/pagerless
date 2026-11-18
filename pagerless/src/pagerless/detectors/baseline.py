"""Seasonal baseline detector (step 6.1): "is this value unusual FOR THIS TIME OF DAY?"

Why not a static threshold: traffic and latency follow a daily rhythm. "rps < 5" fires every night;
"p95 > 100 ms" either misses a slow-but-not-terrible fault or fires at every busy hour.

How:
  1. Cut the season (one simulated day = 600 s, aligned to the wall clock) into `bins` slots.
  2. For each slot, learn what's normal from EARLIER days only (never from the future):
       centre = median, spread = MAD (median absolute deviation) × 1.4826
     Median/MAD are ROBUST: an incident in the history barely moves them (a mean/std would learn
     "incidents are normal"). Neighbouring slots are pooled to get enough samples.
  3. Score a new point: z = (value - centre) / max(spread, floor). The floor stops a perfectly flat
     history from turning a 1 ms wobble into z = 50.
  4. Alert only when `k` of the last `n` points are beyond the threshold in the watched direction:
     one noisy spike isn't an incident.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from statistics import median

Point = tuple[float, float]          # (unix seconds, value)


@dataclass(frozen=True)
class Signal:
    """One time series to watch. direction: "up" (latency, errors), "down" (traffic drop), "both"."""
    name: str
    promql: str
    direction: str = "up"
    rel_floor: float = 0.10           # spread is at least 10 % of the centre...
    abs_floor: float = 0.0            # ...and at least this, in the signal's own unit
    unit: str = ""


@dataclass
class Score:
    t: float
    value: float
    centre: float
    spread: float
    z: float
    anomalous: bool                   # this point alone is beyond the threshold
    alert: bool                       # k of the last n points are: this is what would page


@dataclass
class SeasonalBaseline:
    period_s: float = 600.0
    bins: int = 20
    history_cycles: int = 6           # learn from the last 6 days only (the rhythm can drift)
    min_cycles: int = 3               # need at least 3 earlier days before judging anything
    neighbours: int = 1               # pool ±1 slot
    threshold: float = 4.0
    k: int = 2
    n: int = 3
    _recent: list[bool] = field(default_factory=list, repr=False)

    def slot(self, t: float) -> int:
        return int((t % self.period_s) / self.period_s * self.bins)

    def expected(self, history: list[Point], t: float, signal: Signal) -> tuple[float, float, int] | None:
        """(centre, spread, cycles seen) for time t, from points in `history` strictly before the
        current day's start. `history` must be sorted by time."""
        day_start = t - (t % self.period_s)
        earliest = day_start - self.history_cycles * self.period_s
        lo, hi = bisect_left(history, (earliest, -math.inf)), bisect_left(history, (day_start, -math.inf))
        want = {(self.slot(t) + d) % self.bins for d in range(-self.neighbours, self.neighbours + 1)}
        sample = [v for ts, v in history[lo:hi] if self.slot(ts) in want and not math.isnan(v)]
        cycles = len({int(ts // self.period_s) for ts, v in history[lo:hi] if self.slot(ts) in want})
        if cycles < self.min_cycles or not sample:
            return None
        centre = median(sample)
        mad = median(abs(v - centre) for v in sample) * 1.4826       # ≈ std for normal data
        spread = max(mad, abs(centre) * signal.rel_floor, signal.abs_floor, 1e-9)
        return centre, spread, cycles

    def score(self, history: list[Point], t: float, value: float, signal: Signal) -> Score | None:
        exp = self.expected(history, t, signal)
        if exp is None:
            return None
        centre, spread, _ = exp
        z = (value - centre) / spread
        beyond = {"up": z > self.threshold, "down": z < -self.threshold}.get(signal.direction, abs(z) > self.threshold)
        self._recent = (self._recent + [beyond])[-self.n:]
        return Score(t, value, centre, spread, z, beyond, sum(self._recent) >= self.k)


def backtest(points: list[Point], signal: Signal, detector: SeasonalBaseline | None = None) -> list[Score]:
    """Score every point using only the points before its day: what the detector WOULD have said live."""
    det = detector or SeasonalBaseline()
    points = sorted(p for p in points if not math.isnan(p[1]))
    out = []
    for t, v in points:
        s = det.score(points, t, v, signal)
        if s is not None:
            out.append(s)
    return out


def alert_windows(scores: list[Score], gap_s: float = 90.0) -> list[tuple[float, float, float]]:
    """Merge alerting points into windows: (start, end, worst z)."""
    windows: list[list[float]] = []
    for s in scores:
        if not s.alert:
            continue
        if windows and s.t - windows[-1][1] <= gap_s:
            windows[-1][1] = s.t
            windows[-1][2] = max(windows[-1][2], abs(s.z))
        else:
            windows.append([s.t, s.t, abs(s.z)])
    return [tuple(w) for w in windows]


def static_alerts(points: list[Point], threshold: float, direction: str = "up", k: int = 2, n: int = 3) -> list[float]:
    """The naive alternative, for comparison: a fixed line, same k-of-n rule."""
    recent: list[bool] = []
    fired = []
    for t, v in sorted(points):
        beyond = v > threshold if direction == "up" else v < threshold
        recent = (recent + [beyond])[-n:]
        if sum(recent) >= k:
            fired.append(t)
    return fired
