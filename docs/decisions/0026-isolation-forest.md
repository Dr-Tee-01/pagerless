# 0026 — Isolation Forest: 16 shop features, unsupervised, threshold chosen on validation, graded by the runner

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 6.2: a multivariate detector with precision/recall measured against the answer key. Labelled history: 25 runs over the last day in `sre_bench.ground_truth`, Prometheus keeps 2 days. The detector must never read the answer key.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Model | **scikit-learn 1.9.1 `IsolationForest`** (200 trees) on robust-scaled, log1p features | One-class SVM; autoencoder; LOF | Fast, few knobs, no labels, standard baseline for tabular anomalies |
| Features | **16 shop signals every 30 s** (traffic, 5xx, upstream failures, p95/CPU/memory × 3, ready ratio × 3, restarts) | Everything in Prometheus | The signals faults move; shop only, no chaos series |
| Training data | **Everything in the training period (unsupervised)** | Without known incidents | "Without incidents" (yesterday's clean time) flagged 38-94 % of today's normal time: drift |
| Threshold | **98th percentile of training scores, chosen on a validation window (03:00-08:30), reported on held-out (08:30-12:30)** | The best value seen on the test | Picking on the test is overfitting (journal 019) |
| Grading | **Runner `detect-eval`**: alert windows (file) vs truth windows (+2 min grace): precision, recall by fault type, MTTD; plus share of normal time flagged | Inside the detector | Grader/detector separation, as for the agent |

## Decision
As above.

## Consequences
- ✅ Held-out: precision 100 %, 0 % of normal time flagged, but **recall 22 %** (2/9): it misses bad deploys and CPU stress at a no-false-alarm threshold.
- ✅ The 6.1 baseline catches the error-spike releases (5xx ratio) the forest misses: combine detectors in 6.4.
- ⚠️ Nothing yet watches rollout state (the crash release is invisible to both detectors).
- ⚠️ Contamination (yesterday's bad deploys in training) and drift (memory, releases): retrain often; the validation set was too small and unrepresentative (5 faults, mostly partitions).
