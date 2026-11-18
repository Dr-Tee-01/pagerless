# 024 — Isolation Forest: many signals at once, and an honest precision/recall

**Date:** 2026-11-18 · **Roadmap step:** 6.2 · **Branch:** `step/6.2-isolation-forest` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
▶ Phase 6: ML detection → 🎯 M4
   ✅ 6.1 baselines (one signal at a time)
   ✅ 6.2 Isolation Forest: all signals together, precision/recall vs the answer key   ← this entry
      6.3 log patterns (Drain3) · 6.4 correlator
```
**Analogy:** "guess who" with random questions. An ordinary moment looks like many others and takes many questions to single out; an odd one (calm traffic but slow cart and failing calls) is singled out in two.

## 🎯 Goal
A multivariate metric detector. Done when: precision/recall measured against the ground truth.

## 🧠 Concepts learned
- **Isolation Forest, precision/recall and their trade-off, counting pitfalls, train/validation/held-out, contamination, drift** → [concepts/26-isolation-forest.md](../concepts/26-isolation-forest.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `pagerless/src/pagerless/detectors/iforest.py` | 16 features from Prometheus every 30 s; `IForestDetector` (log1p + RobustScaler + 200-tree IsolationForest, threshold = 98th percentile of training scores, 2 of 3), `explain()`, `windows()` |
| `detectors/__main__.py` | `iforest --train A/B --test C/D --out alerts.json` |
| `pagerless/tests/test_iforest.py` | An unusual *combination* is flagged though each value is ordinary; threshold = quantile; explain; window merging |
| `chaos/runner/runner/detect_eval.py` + `runner detect-eval <file>` | Grader: precision, recall by fault type, MTTD against `sre_bench.ground_truth` (+2 min recovery grace) |
| `pagerless/pyproject.toml` | `scikit-learn>=1.9.1` (+ scipy, numpy) |
| ADR-0026, concept 26 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | PyPI JSON for scikit-learn; `runner.store` query of runs with an injection time | What's available? | scikit-learn 1.9.1 (2 months old); **25 labelled runs** in the last day (9 partitions, 7 bad deploys, 3 CPU, 3 pod kills, 3 latency) |
| 2 | `uv add "scikit-learn>=1.9.1"` | | 1.9.1, scipy 1.18.1, numpy 2.5.5 (first import slow, ~5 min) |
| 3 | Write `iforest.py`, `detect_eval.py`, `detect-eval` command + test | | runner 27 passed |
| 4 | `python -m pagerless.detectors iforest --train 11-17T13:00/11-18T03:00 --test 11-18T03:00/12:30 --out …` (q 0.99) | First model | 16 features; 565 training rows, 767 test rows (rows with a missing feature dropped: the Mac asleep); 7 alert windows, 3.3 % of test rows |
| 5 | `runner detect-eval …` | **Grade it** | **precision 100 %, recall 36 % (5/14)**, MTTD 74 s; caught all 5 partitions, missed every latency, CPU, bad-deploy and pod-kill run |
| 6 | Diagnosis script (scores inside each fault window vs the threshold; `uv run --with pymongo`, grader side only) | Why the misses? | 8 % of training rows were faults (11 runs, yesterday's scenario building); threshold 0.709 above most fault scores: latency 0.70, bad deploys 0.55-0.68, normal median 0.40 |
| 7 | Sweep q = 0.99 … 0.92, training (A) everything vs (B) minus known incidents | The trade-off | A: recall 36 → 100 % as q drops; B "100 % recall" but alert counts odd |
| 8 | Same + share of **normal time flagged** per row | Count honestly | **B flags 38-94 % of normal time** (drift: yesterday's "normal" ≠ today's). A at 0.97: 100 % / 71 %, 0 % normal flagged; at 0.95: 83 % / 86 %, 2.5 % |
| 9 | Sweep without the memory features | Drift suspect | B improves (18-30 % normal flagged) but stays unusable; A without memory at 0.95: 93 % / 79 %, 0.5 % |
| 10 | **Choose q on validation (03:00-08:30), report on held-out (08:30-12:30)** | Don't tune on the test | chosen **q = 0.98**; **held-out: precision 100 %, recall 22 % (2/9), 0.0 % normal time flagged**, MTTD 81 s; missed bad deploys (4), CPU stress (2), pod kill (1) |
| 11 | `pagerless.detectors backtest --from 10:25 --to 11:30` (5xx ratio, p95) | Does the 6.1 baseline catch what the forest missed? | **gateway_5xx_ratio caught all 3 error-spike releases** (z ≈ 24); the crash release is invisible to both (no errors: old pods keep serving) |
| 12 | Default q 0.98; `tests/test_iforest.py`; `uv run pytest -q` | | 52 passed, 1 skipped |
| 13 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

## 👀 What we observed, and what it means
- **The measured result, held-out: precision 100 %, recall 22 %.** When it pages it's right, but it misses most faults at a threshold with no false alarms.
- **Choosing the threshold is the real decision**, and choosing it on the test gives a flattering number (the sweep's "86 % recall" was on the test). The held-out number is the one to believe.
- **Contamination**: yesterday we built and tested bad deploys; to an unsupervised model, a 5xx burst is "seen before".
- **Drift**: a model trained on yesterday's clean time thought most of today was abnormal (new releases, memory levels).
- **Detectors complement each other**: the per-signal baseline catches error spikes the forest misses; nothing watches rollouts yet (the crash release slips past both). That's the case for a correlator (6.4).

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Recall 36 % at q 0.99 | Faults in the training data raised the threshold | Measured the trade-off; validation-chosen q |
| "Training without incidents" alerted most of the time | Drift between yesterday and today | Train unsupervised on recent data; note drift-prone features |
| Window-based precision looked fine for a detector that always alerts | Merged windows | Report the share of normal time flagged |
| `ModuleNotFoundError: pymongo` in the diagnosis | The agent project has no MongoDB driver (by design) | `uv run --with pymongo` for grader-side scripts only |

## 🤔 Decisions made
- [ADR-0026](../decisions/0026-isolation-forest.md): scikit-learn IsolationForest, 16 shop features, unsupervised, threshold chosen on validation (q 0.98), grading in the runner.

## ✅ Check your understanding
1. Why is "86 % recall at q 0.95" from the sweep not the number to report?
2. The model trained without known incidents flagged most of today's normal time. Why?
3. Which detector would you trust for an error-spike release, and why did the forest miss it?

<details><summary>Answers</summary>

1. It was read off the same window we used to compare thresholds, i.e. the threshold was tuned on it. The held-out window (22 %) is the honest number.
2. Drift: yesterday's clean time had other releases, restarts and memory levels, so today's normal looked new. Unsupervised training on recent data drifted less.
3. The 6.1 baseline on the 5xx ratio (z ≈ 24 on all three). The forest had seen 7 similar bad deploys in its training period and learned 5xx bursts as normal-ish (contamination).
</details>

## 💼 Interview talking points
- "I measured my anomaly detector against an answer key from chaos experiments: precision 100 %, recall 22 % on a held-out window, and I can explain why: contamination and drift."
- "I picked the threshold on a validation window, not on the test, and showed how much the test-tuned number would have flattered it."
- "Different detectors catch different faults: the per-signal baseline catches error spikes the forest misses, which is why incidents come from a correlator, not a single model."

## ❓ Open questions / revisit later
- A rollout-state signal (Deployment `Progressing`, unavailable replicas) for crash releases.
- Retrain on a rolling window (e.g. the last 6 h) to limit drift.
- A larger, more varied validation set (SRE-Bench, Phase 9).
- Combine forest + baseline + log patterns in the correlator (6.4) and measure recall again.

## ⏭ Next step
6.3 — Log templates with Drain3: "new or suddenly frequent log pattern" detector; detects a `Connection refused` burst.
