# 26 — Isolation Forest, precision/recall, and honest evaluation

## In one sentence
An **Isolation Forest** finds unusual *combinations* of many signals without labels, by measuring how few random splits it takes to isolate a point; we judge it with **precision** (when it alerts, is it real?) and **recall** (does it catch the faults?), chosen on a **validation** window and reported on a **held-out** one.

## Analogy: "guess who" with random questions
| Isolation Forest | Guess who |
|---|---|
| A tree | One game of random yes/no questions ("is CPU above 0.3?") |
| Isolating a point | Narrowing down to one person |
| An ordinary moment | One of many similar faces: takes many questions |
| An anomaly | The only person with a hat and a beard: found in 2 questions |
| 200 trees | 200 games, averaged |
| Threshold at the 98th percentile | "Stand out more than 98 % of the faces you've seen" |

## How it works (pagerless/detectors/iforest.py)
- **Features**, one row per 30 s: traffic, 5xx ratio, failed upstream calls, p95, CPU and memory for gateway/catalog/cart, ready-replica ratio, restarts (16 numbers).
- **Scaling**: `log1p` for skewed values, then a robust scaler (median/IQR), so no feature dominates by its unit.
- **Score** = how quickly a row is isolated (sklearn's `score_samples`, sign flipped: higher = stranger).
- **Threshold** = a quantile of the training scores; **alert** = 2 of the last 3 rows above it.
- **Explain** = the features furthest from their median in that row: a hint for humans and the agent, not a proof of cause.

## Precision, recall, and how to count them
- **Precision** = alerts during a real fault / all alerts. Low precision = people get paged for nothing and stop trusting the pager.
- **Recall** = faults with at least one alert / all faults. Low recall = incidents nobody notices.
- **The trade-off**: lower the threshold → recall up, precision down. A single number hides it; show the curve.
- **Count carefully**: if nearby alerts merge into windows, a detector that alerts *all the time* gets one huge "correct" window. Also report the **share of normal time flagged** (the false-positive rate per row).
- **A fault's window** includes a short recovery grace (2 min): alerts while the shop recovers aren't false alarms.

## Honest evaluation
- **Train / validation / held-out**: fit the model on the past, choose the threshold on a validation window, report on a held-out window that played no part in any choice. Tuning on the test is overfitting (the same lesson as the agent eval, journal 019).
- **Small, unrepresentative validation sets mislead**: our validation half was mostly network partitions (easy), so the chosen threshold was too strict for the held-out half's bad deploys.
- **Contamination**: unsupervised training data contains incidents. If an incident type is *common* in the training period (we built and tested bad deploys yesterday), the forest learns it as normal.
- **Drift**: "normal" changes (releases, restarts, memory levels). A model trained on clean but *old* data flagged most of today's normal time. Retrain regularly; prefer features that don't drift (rates and ratios over absolute memory).

## Common mistakes
- Picking the threshold on the test data and reporting that number.
- Precision from merged windows only (hides "always alerting").
- Training only on "clean" data from a different era (drift) or on data full of one incident type (contamination).
- Reading the explanation as the root cause.
- Expecting one detector to catch everything: different faults move different signals.

## Interview questions
1. How does an Isolation Forest decide a point is anomalous?
2. Your detector has 100 % precision and 22 % recall. Is that good?
3. Why must the threshold be chosen on a validation window rather than the test window?
4. What are contamination and drift, and how did each hurt here?

<details><summary>Answers</summary>

1. Random trees split the data on random features at random values. Anomalies sit in sparse regions and get isolated in few splits; the average path length over many trees is turned into a score.
2. It never cries wolf but misses most faults: fine as one input to a correlator, not on its own. Lowering the threshold raises recall at a price in false alarms; combining detectors (the baseline caught the bad deploys) raises recall without that price.
3. Any choice made by looking at the test results fits the test. The reported number is then optimistic and won't hold on new data. Choose on validation, report once on held-out.
4. Contamination: incidents in the training data are learned as normal (yesterday's 7 bad deploys made today's look familiar). Drift: normal behaviour changes over time (new releases, memory levels), so a model trained on old clean data flags today's normal time.
</details>
