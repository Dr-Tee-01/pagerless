# 36 — Designing a benchmark: coverage, red herrings, negative tests, reproducibility

## In one sentence
A benchmark is an exam: it's only meaningful if it **covers** the kinds of failures you care about, includes **trick questions** (red herrings), includes questions whose answer is **"nothing is wrong"** (negative tests), and asks **the same question every time** (reproducible).

## Analogy: a driving test
| SRE-Bench | Driving test |
|---|---|
| 12 failure scenarios across 5 fault types | Parking, junctions, motorway, night, rain |
| Red herring (a harmless recent change) | A parked car with its indicator on: don't react to it |
| Negative test (no fault, alert fires anyway) | "Is anything wrong with the car?" "No." |
| Reproducible fingerprint | Every candidate gets the same route and conditions |
| Answer key never visible to the agent | The examiner's sheet stays on the examiner's lap |

## What SRE-Bench contains (`chaos/runner/runner/scenarios.py`)
- **12 failures**, every fault type at least twice, across gateway / cart / catalog:
  - pod kills;
  - latency on catalog and cart;
  - partitions cart↔redis, catalog↔mongo, cart↔catalog;
  - CPU on gateway and catalog;
  - 3 bad releases (crash, errors, leak).
- **Red herrings**: the same faults, with a `Decoy` 2 minutes earlier: a same-image restart or a scale-up of an **innocent** service. Real incidents often come with an unrelated change nearby; "blame the last change" is the most common human (and agent) shortcut.
- **Negative tests** (`NoFault`): nothing is injected but the agent is paged, once cold and once right after an innocent restart. The right answer is `none`. Without negatives, an agent that always names *something* looks perfect.

## Reproducibility: fingerprints
Each run's impact (injection → recovery) becomes a coarse fingerprint:
- error band: none < 0.5 %, some < 5 %, many ≥ 5 %;
- services with p95 ≥ 500 ms;
- not-ready pods, restarts, OOM kills;
- services with CPU > 50 % throttled.

A scenario is reproducible if its runs share the fingerprint. Coarse on purpose: 0.2 % vs 0.4 % errors is noise; "none" vs "many" is a different exam question.

## Design rules learned along the way
- **Opaque names everywhere the agent can look** (chaos objects `sb-<run id>`, release tags `0.10.2`), and the answer key in a store the agent can't read (journals 014, 017).
- **Same alert for different causes** (errors / latency / rollout): alerts describe symptoms, so the agent must do the diagnosis.
- **Decoys must be innocent by construction** (a test checks the decoy's target is never the root cause) and inside the agent's look-back window (here 2 min before).
- **Spacing**: evidence from the previous run must age out of the tools' windows (13 min in evals).
- **Keep the vocabulary closed** (fault types + services + `none`) so grading is exact.

## Common mistakes
- Only "happy" faults (every question has a culprit).
- Scenarios whose effect varies run to run (then accuracy measures luck).
- Leaking the answer through names, labels, logs or tracebacks.
- Tuning the agent on the same runs you report (report held-out runs).

## Interview questions
1. Why include negative tests in an incident benchmark?
2. What makes a red herring fair?
3. How do you show a scenario is reproducible without perfect determinism?

<details><summary>Answers</summary>

1. An agent that always blames something scores well on fault-only benchmarks but pages people and triggers actions for nothing. Negative tests measure whether it can say "nothing is wrong".
2. It's genuinely innocent (it can't be the cause), realistic (a change that really happens), and visible to the agent (inside its look-back), so ignoring it requires actual reasoning.
3. Compare coarse fingerprints of the impact across runs (error band, which services slowed, restarts), not exact numbers. Same fingerprint = same exam question; a different one means the scenario's outcome depends on timing or luck.
</details>
