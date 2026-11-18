# 023 — Baselines: a detector that knows what "normal for this time of day" looks like

**Date:** 2026-11-18 · **Roadmap step:** 6.1 · **Branch:** `step/6.1-baselines` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phase 5: Kafka (shop events + replayable telemetry)
▶ Phase 6: ML detection → 🎯 M4 "detects on its own"
   ✅ 6.1 baselines: flags injected latency, ignores normal peaks   ← this entry
      6.2 Isolation Forest (precision/recall) · 6.3 log patterns · 6.4 correlator
```
**Analogy:** a shopkeeper who knows Tuesday 3 am is always quiet and Saturday noon is always busy, and only worries when today is unusual for this hour, rather than panicking every night because "there are fewer than 5 customers".

## 🎯 Goal
A seasonal baseline detector on metrics. Done when: it flags injected latency and ignores normal peaks.

## 🧠 Concepts learned
- **Seasonality, slots, robust z-scores (median/MAD), floors, k-of-n, look-ahead bias, why static thresholds fail** → [concepts/25-baselines.md](../concepts/25-baselines.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `pagerless/src/pagerless/detectors/baseline.py` | `SeasonalBaseline` (20 slots per 600 s day, same slot ±1 in the previous 6 days, median + 1.4826×MAD, floors, z > 4, 2 of 3), `backtest()` (no look-ahead), `alert_windows()`, `static_alerts()` for comparison |
| `detectors/signals.py` | gateway rps (down), 5xx ratio (up), p95 of gateway / catalog / cart / orders (up) |
| `detectors/prom.py`, `detectors/__main__.py` | Prometheus range queries; `backtest` and live `watch` |
| `pagerless/tests/test_baseline.py` | 7 tests on synthetic days: quiet on normal days, flags +300 ms within 2 points, nights normal (a static line fires every night), traffic drop flagged, robust to an old incident, one spike ignored, needs 3 days |
| `services/loadgen/locustfile.py` (0.3) | The simulated day follows the **wall clock** (midnight at hh:00, hh:10 … UTC), so restarts don't shift it |
| ADR-0025, concept 25 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/6.1-baselines`; Prometheus range queries for gateway rps and p95 (90 min, 60 s step) | Look at the rhythm | rps 2.0 → 18.8 and back every 10 min. **The last 3 points: rps 0.37, p95 10 s**: something was wrong right now |
| 2 | `kubectl get pods -A`; `kubectl -n shop get events`; `curl localhost:8007` | What's broken? | Probes timing out on every node, `kube-controller-manager` in Error, Mongo ping timeouts, gateway unreachable |
| 3 | `docker stats`; `free -m`; `top -b -n 2` on the workers | Why? | Nodes at ~9 of 10 cores, **load average 107**, ~50 % kernel time, 72 MB free, 767 MB swap |
| 4 | `kubectl -n loadgen scale deploy/loadgen --replicas=0`; `docker compose stop mongo redis` | Relieve the laptop | |
| 5 | `/proc/loadavg` every 20 s | Recovering? | 75 → 17 in 2.5 min; gateway 200 in 0.16 s; controller manager had lost its leader lease (API server too slow) |
| 6 | `pmset -g log` | Root cause | **Mac at 2 % battery** (`BatteryHealth Warning` 20:36 IST), **Low Power Sleep 20:51, woke 20:53 on the charger**: everything caught up at once |
| 7 | loadgen: `simulated_hour(time.time(), …)`, 0.3; `k8s-up.sh` | Make the season stable | exit 0; shoppers report sim hour 11.26 vs 11.31 from the clock |
| 8 | Write `detectors/`; `uv run pytest -q` | Detector + synthetic tests | 6 passed, 1 failed on my own count (the static line fired 20 times, I'd asserted > 20) → assert "every night" → **48 passed** |
| 9 | `python -m pagerless.detectors backtest --from 13:00 --to 15:20` | Real data, no injected faults | **gateway_rps: 0 seasonal alerts vs 71 static (< 5 req/s, every night).** Latency alerts at 14:53-15:14 on every service, both detectors |
| 10 | Raw gateway p95 14:50-15:16; `pmset -g log` | False alarms? | No: p95 reached **8.5 s** at 15:03 while the Mac was at 2 % battery. A real incident we didn't inject, caught by both |
| 11 | 5xx ratio: `or vector(0)` | "0 points judged" | 281 judged, 0 alerts (no errors) |
| 12 | `watch` mode; started in the background at 15:59 | Live detector | judging from ~16:04 (3 clean days); **quiet** through the normal peaks |
| 13 | 💥 `runner run delay-catalog --jitter 0 --observe 240 --cooldown 0` (16:07:23-16:11:24) | **The done-when test** | impact: 1 gateway 5xx of 1,754; peak p95 gateway 2.2 s, catalog 0.96 s |
| 14 | The watcher's log | Did it notice? | **16:08:24 🚨 gateway_p95 1.989 s (normal ≈ 0.022, z 98)**, catalog_p95 0.953 s (z 47), cart_p95 0.932 s (z 46): **61 s after injection** (2 points of 30 s); ✅ back to normal after 240-270 s |
| 15 | `backtest --from 15:35` (+ static 50 ms for latency) | Whole clean stretch | latency: only the fault, for both the baseline and the 50 ms line; traffic: baseline 4 alerts at 15:41 (its history still reached into the old rhythm before 15:34), static 22 |
| 16 | `backtest --from 16:05` | Only where 3 clean days exist | **Only the injected fault** (gateway, catalog, cart p95); traffic 0 vs static 5 |
| 17 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

## 👀 What we observed, and what it means
- **Static thresholds fail exactly where the roadmap said**: on traffic a fixed line fires every night (71 alerts in 2 h 20 min); the baseline stays quiet because nights are *normal* at night.
- **Real incidents aren't only the ones we inject**: the low battery throttled the Mac and both detectors fired. A good detector notices what nobody planned.
- **The season must be anchored to something stable** (the wall clock), or every restart scrambles what "this time of day" means.
- **The laptop is part of the system**: on battery, the whole cluster degrades.
- **Detection in one minute**: the +300 ms fault was flagged on exactly the three services it touched (gateway, catalog, cart; not orders) after two 30 s points, and cleared when it ended.
- **Honest comparison**: on latency, a fixed 50 ms line did as well here, because this shop's peaks raise latency only mildly. The baseline's advantage is on signals with a big daily swing (traffic). Seasonal baselines matter most where "normal" changes a lot over the day.
- **A baseline is only as good as its history**: points judged with history from the old rhythm raised a false traffic alarm. Wait for clean days after any change to the rhythm.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| The whole cluster thrashing | Mac at 2 % battery, then sleep/wake | Paused load, recovered in ~3 min; keep the Mac plugged in |
| Baseline would misalign after restarts | Simulated day started with Locust | Wall-clock day (loadgen 0.3) |
| 5xx ratio empty | No 5xx → no numerator series | `or vector(0)` |
| One test failed | My expected count, not the detector | Assert "fires every night" |

## 🤔 Decisions made
- [ADR-0025](../decisions/0025-seasonal-baseline.md): per-slot median/MAD over 6 earlier days, z > 4 in 2 of 3, wall-clock season, Prometheus as the source (Kafka's metric types are lost), CLI first.

## ✅ Check your understanding
1. Why did the fixed "rps < 5" line fire 71 times while the baseline fired 0?
2. Why median and MAD rather than mean and standard deviation for the baseline?
3. The detector needs "3 earlier days" before it judges anything. How long is that here, and why can't it judge sooner?

<details><summary>Answers</summary>

1. Every simulated night the traffic really is below 5 req/s. The line can't know that's normal; the baseline compares night with earlier nights.
2. A past incident in the history would pull a mean up and widen a standard deviation, so the next incident would look normal. The median and MAD barely move when one day in six is bad.
3. 30 minutes (3 × 10-minute days). With fewer days the "normal" for a slot rests on one or two samples, which can't tell noise from signal; and it may only use EARLIER days (no look-ahead).
</details>

## 💼 Interview talking points
- "I replaced static thresholds with a seasonal baseline (robust z-scores per time-of-day slot): zero false alarms on traffic where a fixed threshold fired every night."
- "My backtests use only data the detector could have seen at the time: no look-ahead."
- "It caught an incident I didn't inject: my laptop throttling at 2 % battery."

## ❓ Open questions / revisit later
- Weekly seasonality and holidays (real shops); here one season.
- Read from the Kafka stream once metric types survive it (journal 022).
- Alerts go to stdout; the correlator (6.4) will group them into incidents.

## ⏭ Next step
6.2 — Isolation Forest: multivariate detection, precision/recall against the answer key.
