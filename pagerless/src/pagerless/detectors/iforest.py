"""Multivariate anomaly detection with an Isolation Forest (step 6.2).

The baseline (6.1) watches one number at a time. Many faults show up as an unusual COMBINATION:
"catalog's CPU is normal, traffic is normal, but cart's latency doubled and gateway calls fail".
An Isolation Forest looks at all signals together.

How it works (the idea in one paragraph): build many random trees; each tree splits the data on a random
feature at a random value, again and again, until every point sits alone. Ordinary points live in dense
crowds and take many splits to isolate; unusual points are isolated in few splits. The anomaly score is
"how quickly is this point isolated, on average over the trees". No labels needed (unsupervised).

Pipeline:
  features  every 30 s, one row: traffic, 5xx ratio, p95 per service, CPU and memory per service,
            ready replicas, restarts, failed upstream calls (FEATURES below)
  scaling   log1p for skewed things (latency, rates), then RobustScaler (median/IQR, like 6.1)
  train     on a training period (unsupervised: it may contain incidents; they're a small fraction)
  threshold the 98th percentile of the training scores = "rarer than 2 % of the training time"
  alert     2 of the last 3 rows above the threshold (as in 6.1)
The detector never sees the answer key. Grading happens in the runner (python -m runner detect-eval).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler

from pagerless.detectors.prom import range_query


def _p95(app: str) -> str:
    return f'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{namespace="shop", app="{app}"}}[1m])))'


def _cpu(app: str) -> str:
    return f'sum(rate(container_cpu_usage_seconds_total{{namespace="shop", container="{app}"}}[1m]))'


def _mem(app: str) -> str:
    return f'max(container_memory_working_set_bytes{{namespace="shop", container="{app}"}}) / 1048576'


def _ready(app: str) -> str:
    return (f'sum(kube_deployment_status_replicas_available{{namespace="shop", deployment="{app}"}}) '
            f'/ sum(kube_deployment_spec_replicas{{namespace="shop", deployment="{app}"}})')


# name → (PromQL, log1p?)   Shop metrics only: never chaos-mesh series (concept 19).
FEATURES: dict[str, tuple[str, bool]] = {
    "gateway_rps": ('sum(rate(http_requests_total{namespace="shop", app="gateway"}[1m]))', True),
    "gateway_5xx_ratio": ('(sum(rate(http_requests_total{namespace="shop", app="gateway", status=~"5.."}[1m])) or vector(0))'
                          ' / sum(rate(http_requests_total{namespace="shop", app="gateway"}[1m]))', False),
    "upstream_failures": ('sum(rate(upstream_requests_total{namespace="shop", outcome=~"5xx|timeout|unreachable"}[1m])) or vector(0)', True),
    **{f"{a}_p95": (_p95(a), True) for a in ("gateway", "catalog", "cart")},
    **{f"{a}_cpu": (_cpu(a), True) for a in ("gateway", "catalog", "cart")},
    **{f"{a}_mem_mb": (_mem(a), True) for a in ("gateway", "catalog", "cart")},
    **{f"{a}_ready": (_ready(a), False) for a in ("catalog", "cart", "gateway")},
    "restarts_5m": ('sum(increase(kube_pod_container_status_restarts_total{namespace="shop"}[5m])) or vector(0)', True),
}


def load_features(start: float, end: float, step: float = 30.0) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """(timestamps, matrix rows × features, feature names). Rows with any missing feature are dropped
    (e.g. while Prometheus wasn't scraping: the Mac asleep)."""
    names = list(FEATURES)
    columns: dict[str, dict[float, float]] = {}
    for name in names:
        columns[name] = dict(range_query(FEATURES[name][0], start, end, step))
    times = sorted(set.intersection(*(set(c) for c in columns.values())))
    rows, kept = [], []
    for t in times:
        row = [columns[n][t] for n in names]
        if any(math.isnan(v) or math.isinf(v) for v in row):
            continue
        rows.append([math.log1p(max(v, 0.0)) if FEATURES[n][1] else v for n, v in zip(names, row)])
        kept.append(t)
    return np.array(kept), np.array(rows), names


@dataclass
class IForestDetector:
    trees: int = 200
    quantile: float = 0.98            # chosen on a validation window, not on the test (journal 024)
    k: int = 2
    n: int = 3
    seed: int = 7

    def fit(self, X: np.ndarray) -> "IForestDetector":
        self.scaler = RobustScaler().fit(X)
        Z = self.scaler.transform(X)
        self.model = IsolationForest(n_estimators=self.trees, random_state=self.seed).fit(Z)
        self.threshold = float(np.quantile(self.anomaly_score(X), self.quantile))
        return self

    def anomaly_score(self, X: np.ndarray) -> np.ndarray:
        """Higher = more unusual (sklearn's score_samples is higher = more normal, so flip it)."""
        return -self.model.score_samples(self.scaler.transform(X))

    def alerts(self, X: np.ndarray) -> np.ndarray:
        """True where k of the last n rows (including this one) score above the threshold."""
        above = self.anomaly_score(X) > self.threshold
        out = np.zeros(len(above), dtype=bool)
        for i in range(len(above)):
            out[i] = above[max(0, i - self.n + 1): i + 1].sum() >= self.k
        return out

    def explain(self, x: np.ndarray, names: list[str], top: int = 3) -> list[tuple[str, float]]:
        """Which features are furthest from normal in this row (robust z after scaling): a hint, not proof."""
        z = self.scaler.transform(x.reshape(1, -1))[0]
        order = np.argsort(-np.abs(z))[:top]
        return [(names[i], float(z[i])) for i in order]


def windows(times: np.ndarray, flags: np.ndarray, gap_s: float = 90.0) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for t, f in zip(times, flags):
        if not f:
            continue
        if out and t - out[-1][1] <= gap_s:
            out[-1][1] = float(t)
        else:
            out.append([float(t), float(t)])
    return [tuple(w) for w in out]
