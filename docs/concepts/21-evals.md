# 21 — Evals: measuring an AI system instead of trusting demos

## In one sentence
An **eval** runs the AI system on many cases with known answers, grades each answer automatically, and reports a number (accuracy, cost, time), so you can tell whether a change made the system better or just made one demo look good.

## Analogy: a driving test
| Eval | Driving test |
|---|---|
| Scenario runner (the grader) | The examiner, who knows the route |
| Agent in a separate process | The driver: sees only the road, never the examiner's sheet |
| Symptom alert | "Turn left at the next junction": what to react to, not the answer |
| `sre_bench.ground_truth` | The examiner's marking sheet |
| `sre_bench.agent_results` | The scored test, filed |
| Seeded random plan | Different routes, but the same set for every candidate |
| Spacing between runs | Not starting the next manoeuvre while the last one is still in the mirror |
| Prompt version hash | Which driving school trained the driver |

## How it works

### The harness (`python -m runner eval`)
```
plan = shuffle(eval set, seed)                 # reproducible, every scenario each round
for each scenario:
    runner thread: gate → jitter → record truth → inject → keep `observe` s → remove → recover
    on injection + 45 s: page the agent (separate process) with a SYMPTOM alert
    grade: report.fault_type == truth.fault_type, report.root_cause_service == truth.root_cause_service
    store the result (+ the full investigation trail, tokens, timings, prompt version)
    wait `spacing` s
print accuracy (type, service, both), per scenario, tokens, time to answer
```

### Design rules that make the number mean something
- **Separation:** the grader holds the answer key; the agent process never gets it (different process, no `sre_bench` access, no scenario names).
- **Symptom alerts:** "gateway 5xx above 5%", not "cart can't reach Redis". The alert is what monitoring would page on; choosing it per scenario is realistic (a latency fault pages a latency alert).
- **Fixed vocabulary:** grading is a field comparison, no human judgement.
- **Reproducible plan:** a seed fixes the order; the same plan can be re-run after a change.
- **Spacing > look-back windows:** otherwise evidence from the previous run leaks in (journal 018).
- **Version everything that affects results:** the model(s) and a hash of the prompt file are stored with each result. A prompt change is a new system: compare like with like.

### Reading the result
- **Accuracy alone hides a lot.** Look per scenario (which fault types fail?), per field (right service, wrong type?), and at confidence (a confident wrong answer is worse than "unknown").
- **Small n:** 10 runs give a rough number (±15 percentage points); trends need more runs and repeated plans (SRE-Bench, Phase 9).
- **Don't tune on the test:** fixing the prompt after each failure on the same scenarios is how evals become overfitted. Prefer general domain rules ("a release is a suspect only if it went out minutes before") over scenario-specific hints, and keep a held-out set later.

## How Pagerless uses it
- **4.4:** the first accuracy number (milestone M3).
- **Phase 6+:** the same harness measures detectors (MTTD) and later remediation (MTTR).
- **Phase 9 (SRE-Bench):** many seeds, more scenarios, several models: accuracy vs tokens vs time, and grading the evidence, not just the label.

## Commands
```bash
cd chaos/runner
uv run python -m runner eval --runs 1 --seed 1                 # one round (~6 min) to check the harness
uv run python -m runner eval --runs 10 --seed 1                # the 10-run eval (~3 h with spacing)
uv run python -m runner eval-report                            # accuracy from stored results
uv run python -m runner eval-report --prompt <hash>            # only one prompt version
```

## Common mistakes
- **Demo-driven development:** one good run proves nothing.
- **Leaking the answer** to the system under test (names, the alert text, shared processes or databases).
- **Changing the prompt and comparing with old numbers.**
- **Overfitting to the eval set** with scenario-specific hints.
- **Ignoring confidence and cost** (tokens, seconds).
- **Back-to-back runs** that contaminate each other.

## Interview questions
1. Why does the agent run in a separate process from the grader?
2. You changed the prompt and accuracy went from 60% to 70% over 10 runs. Is it better?
3. What's the difference between a good prompt fix and overfitting to your eval?
4. Why store a hash of the prompt with every result?

<details><summary>Answers</summary>

1. So the agent can't reach the answer key even by accident: separate memory, no database credentials, nothing but the alert text crosses over.
2. Not necessarily: with 10 runs, one answer is 10 points; the difference is within noise. Re-run the same seeded plan several times, compare per scenario, and look at confidence and cost too.
3. A good fix is general knowledge true for any incident (how to tell latency from a partition; when a release is a suspect). Overfitting is a hint that only helps the scenarios you test ("Redis problems are partitions").
4. The prompt is part of the system under test; results from different prompts aren't comparable, so each result must say which version produced it.
</details>
