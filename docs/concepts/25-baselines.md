# 25 — Baselines: seasonality, robust z-scores, and why static thresholds fail

## In one sentence
A **baseline** is what a metric normally looks like **at this time of day**; a detector flags a point when it is many "typical spreads" away from that (a **z-score**), using **robust** statistics so past incidents don't become the new normal.

## Analogy: the shopkeeper
| Detector | Shopkeeper |
|---|---|
| Static threshold "fewer than 5 customers = problem" | Panicking every night when the shop is quiet |
| Seasonal baseline | "Tuesdays at 3 am we always have 2 customers; Saturdays at noon, 40" |
| Bins / slots of the day | The hours on the shopkeeper's mental timetable |
| Median and MAD | "Usually about 12, give or take 3", ignoring the day the fire alarm went off |
| z-score | "This is 8 'give-or-takes' away from usual" |
| k of n points | Waiting to see if the queue is still weird a minute later before calling the manager |

## How it works (pagerless/detectors/baseline.py)
1. **Season**: one simulated day = 600 s, aligned to the wall clock (simulated midnight at hh:00, hh:10…). Real shops use 24 h (and often a weekly season too).
2. **Slots**: the day is cut into 20 slots of 30 s. For a point at time *t* we look at the **same slot (±1) in the previous 6 days**, never at the future (no look-ahead: a backtest must only use what the detector would have known).
3. **Robust centre and spread**: centre = median, spread = 1.4826 × MAD (median absolute deviation; ×1.4826 makes it comparable to a standard deviation). One bad day in six barely moves them; a mean and standard deviation would learn the incident as normal.
4. **Floors**: spread ≥ 10 % of the centre and ≥ an absolute floor (20 ms for latency, 0.5 req/s for traffic). Without it, a very flat history turns a 2 ms wobble into z = 50.
5. **z = (value − centre) / spread**, checked in the signal's direction (latency and errors: up; traffic: down).
6. **k of n**: alert when 2 of the last 3 points are beyond z = 4. One spike is noise; two in a row is a pattern.

### Why static thresholds fail
- **Traffic**: "page me if rps < 5" fires every simulated night (71 alerts in 2 h 20 min of normal operation); the baseline: 0.
- **Latency**: a line high enough to ignore the busiest hour is too high to see a fault at night; a line low enough for the night fires at every peak.
- A baseline adapts to each time of day, and a threshold of z = 4 means "4 typical spreads", whatever the unit.

### Measuring a detector
- **Backtest**: replay history through the detector as if live (`python -m pagerless.detectors backtest`).
- **Time to detect** (MTTD: mean time to detect): from the fault starting to the first alert.
- **False alarms** on normal stretches; precision/recall against the answer key comes in 6.2.

## Common mistakes
- **Look-ahead**: computing the baseline with data from after the point (the backtest looks perfect, the live detector doesn't).
- **Mean/std on data containing incidents** (the incident becomes normal).
- **No floor** on the spread (false alarms on tiny wobbles).
- **Single-point alerts** (noise pages people at 3 am).
- **A season that isn't aligned to anything stable**: our shoppers' "day" used to start when the pod started, so a restart shifted the rhythm; now it follows the clock.

## Interview questions
1. Why does a static threshold on request rate fail for a shop?
2. Why median and MAD instead of mean and standard deviation?
3. What is look-ahead bias in a backtest?
4. Why require 2 of 3 points before alerting?

<details><summary>Answers</summary>

1. Traffic has a daily rhythm: a line low enough to catch an outage at the peak is crossed every night (false alarms); a line low enough to stay quiet at night misses a big drop at the peak.
2. They're robust to outliers: a past incident in the history barely moves them, whereas a mean and standard deviation would widen to "expect" incidents and stop alerting on the next one.
3. Using information the detector couldn't have had at that time (e.g. the whole day's median, including later points). The backtest then looks better than the detector would be live.
4. Single points are often noise (one slow request, a GC pause, a scrape glitch). Requiring persistence trades a few seconds of detection time for far fewer false alarms.
</details>
