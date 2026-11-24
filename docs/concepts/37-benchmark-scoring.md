# 37 — Scoring a benchmark: accuracy with intervals, baselines, MTTD and MTTR

## In one sentence
A score means something only **next to a baseline** (what would a dumb rule get?), **with an interval** (how sure can we be with this many runs?), and **split by question type** (faults, red herrings, "nothing is wrong"), plus the times that matter in operations: how fast a problem is **detected** (MTTD), **diagnosed**, and **repaired** (MTTR).

## Analogy: a weather forecaster
| SRE-Bench | Weather forecasting |
|---|---|
| Agent accuracy | The forecaster's hit rate |
| Baseline "always most common" | "Tomorrow will be like the average day" |
| Baseline "blame the last rollout" | "Tomorrow will be like today" (persistence): hard to beat, often right for the wrong reason |
| 95 % interval | 8 right out of 10 days doesn't prove an 80 % forecaster |
| MTTD / time to diagnosis / MTTR | When the storm was spotted, explained, and the warning lifted |

## What SRE-Bench measures (`chaos/runner/runner/bench.py`)
- **Root cause right** = fault type AND service both match the answer key, reported for failures, red herrings and negatives separately, and overall.
- **95 % Wilson interval** for every rate. With n = 36, one run moves the rate ~3 points, and 30/36 (83 %) has an interval of roughly 68–92 %. Two agent versions whose intervals overlap heavily aren't proven different.
- **Baselines**, graded exactly like the agent, using only what they could have seen at the page:
  - *blame the last rollout*: the most recent Deployment rollout in the last 30 min, as `bad_deploy`; nothing recent → `none`. It gets bad releases right and falls for every decoy.
  - *always the most common answer* in the bench.
- **Correlator top-1 / top-3** (service only): is the right service the first, or among the first three, suspects of the incident overlapping the fault?
- **MTTD** = fault → start of the first overlapping incident (detectors + correlator, step 6). Resolution ≈ 30 s (detector slots).
- **Time to diagnosis** = fault → the agent's report (the page is fixed at fault + 45 s).
- **MTTR** = fault → a remediation verified healthy (step 8.3), **only where the action followed a correct diagnosis**. An action after a wrong diagnosis (a delay diagnosed as CPU → scale +1) can complete and be verified healthy while fixing nothing; it's counted separately as "acted on a wrong diagnosis". Everything else is "escalated" (a human fixes it), counted, not hidden.
- **Measure only what still exists.** Detection needs the metrics and logs around each fault, and they're kept 48 h. Runs older than that are "not measured", never "missed"; correlate at the end of each batch so none age out.

## Why these choices
- **Separate the question types.** An agent can look great overall by always naming a culprit (high on faults, zero on negatives), or by always saying "none".
- **Baselines keep you honest.** If "blame the last rollout" scored 80 %, an LLM agent at 85 % would be an expensive way to gain 5 points.
- **Fixed, seeded plan, resumable.** The free tier allows ~12 runs per day; a plan fixed at creation means three days of batches are still one exam.
- **Infrastructure failures don't count** (the agent never started: no key, no quota). They're the harness, not the agent; the batch stops and the run is retried.

## What the real run taught (journal 035)
- **36 runs: agent 58 % (42–73) vs both baselines 25 % (14–41).** The only safe claim is the one where intervals don't overlap.
- **Same code, batches of 5/14, 7/10, 9/12.** Small batches swing with conditions (an overloaded machine, leftover changes): never compare batches of 10.
- **"Completed" ≠ "fixed".** 8 automatic actions completed, 1 was a real fix.
- **Resolution.** An MTTD of "0 s" means "inside the detector's first 30–60 s slot", not instant.

## Common mistakes
- Reporting one accuracy number without n or an interval.
- No baseline (or a straw-man baseline nobody would use).
- Averaging MTTR over runs where nothing was repaired, or where the action followed a wrong diagnosis.
- Counting unmeasurable runs (telemetry expired) as misses.
- Mixing runs from different prompt/code versions in one score (each result records `prompt_version` and the commit).

## Interview questions
1. Your agent scores 30/36. What else do you need before calling it good?
2. Why is "blame the last rollout" a strong baseline, and how do red herrings expose it?
3. Why report MTTR only over runs Pagerless repaired?

<details><summary>Answers</summary>

1. The interval (≈ 68–92 %), the split by question type (does it say "none" when nothing's wrong?), and the baselines' scores on the same runs. If a trivial rule scores 28/36, the agent adds little.
2. Bad releases are a very common cause, and "the last change did it" is often right. A red herring puts an innocent change right before an unrelated fault, so the rule blames the innocent change; an agent that reads evidence shouldn't.
3. Where a human had to act (network faults, escalations), the time measures the human, not Pagerless. Those are reported as counts of escalations instead.
</details>
