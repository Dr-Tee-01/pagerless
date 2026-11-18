"""Isolation Forest on synthetic multivariate data (no cluster needed)."""

import numpy as np

from pagerless.detectors.iforest import IForestDetector, windows


def normal_rows(n: int, seed: int = 0) -> np.ndarray:
    """3 correlated signals: load drives latency and CPU, as in the shop."""
    rng = np.random.default_rng(seed)
    load = rng.uniform(0, 1, n)
    return np.column_stack([load, 0.02 + 0.03 * load + rng.normal(0, 0.002, n), 0.1 + 0.4 * load + rng.normal(0, 0.02, n)])


def test_an_unusual_combination_is_flagged_though_each_value_is_ordinary():
    det = IForestDetector(quantile=0.98).fit(normal_rows(2000))
    X = normal_rows(300, seed=1)
    X[200:210] = [0.1, 0.05, 0.14]        # low load but peak-hour latency: each value is seen often, the pair never
    flags = det.alerts(X)
    assert flags[201:210].all()
    assert flags[:200].mean() < 0.05      # few false alarms on normal rows


def test_threshold_is_the_chosen_quantile_of_training_scores():
    X = normal_rows(2000)
    det = IForestDetector(quantile=0.98).fit(X)
    assert abs((det.anomaly_score(X) > det.threshold).mean() - 0.02) < 0.005


def test_explain_points_at_the_odd_feature():
    det = IForestDetector().fit(normal_rows(2000))
    names = ["load", "latency", "cpu"]
    assert det.explain(np.array([0.5, 0.5, 0.3]), names)[0][0] == "latency"


def test_windows_merge_nearby_alerts():
    t = np.arange(0, 600, 30.0)
    f = np.zeros(len(t), dtype=bool)
    f[[2, 3, 5, 15]] = True
    assert windows(t, f) == [(60.0, 150.0), (450.0, 450.0)]
