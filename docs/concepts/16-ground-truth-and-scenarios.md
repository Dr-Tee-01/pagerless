# 16 — Ground truth: turning chaos experiments into an answer key

## In one sentence
**Ground truth** is the recorded, known-correct answer for each injected failure (what was broken, where, when, and what it cost), written by the scenario runner *at the moment it injects*, so an AI's diagnosis can later be graded objectively.

## Analogy: an exam with a sealed answer key
| Scenario runner | Exam |
|---|---|
| Scenario catalogue | The question bank |
| One run | One exam question, asked at an unannounced time (jitter) |
| `ground_truth` record | The answer key for that question, sealed (`sre_bench` DB, no agent access) |
| Steady-state gate | Don't start the exam while the hall is on fire |
| Cool-down | Clear the room before the next question |
| `impact` | How hard the question was (errors, latency, recovery time) |
| Pagerless (Phase 4) | The student |
| SRE-Bench (Phase 9) | Grading every answer against the key |

## How it works

### The run lifecycle
```
GATE ─► JITTER ─► RECORD(injecting) ─► INJECT ─► confirm targets ─► OBSERVE ─► REMOVE (always)
                                                                          │
                     COOL-DOWN ◄─ IMPACT (Prometheus) ◄─ RECOVER (steady state again)
```
- **Gate:** shoppers active (> 0.5 rps), gateway 5xx < 0.05/s, no pod not-ready or pending, **no other chaos running**. Injecting into an already-sick shop would make the answer key wrong.
- **Jitter:** a random 0–N s delay, so the injection time can't be guessed from the run start.
- **Record before inject:** if the runner dies mid-run, the answer key still says what was attempted (status `injecting`/`failed`).
- **Confirm targets:** Chaos Mesh's `containerRecords` say exactly which pods were hit; that's recorded, not assumed.
- **Remove in `finally`:** the fault is always deleted, even on errors.
- **Impact:** measured from Prometheus over [injected_at, recovered_at]: gateway requests and 5xx, peak p95 per service, dependency errors, upstream failures, peak CPU throttling, peak pods not ready.
- **Cool-down:** lets metrics return to baseline before the next run (lesson from journal 013).

### The ground-truth record (MongoDB `sre_bench.ground_truth`)
```json
{
  "run_id": "…", "scenario": "partition-catalog-mongo", "status": "completed",
  "ground_truth": {"fault_type": "network_partition", "root_cause_service": "catalog",
                   "root_cause_component": "network: catalog <-> mongo", "expected_symptoms": ["…"]},
  "chaos": {"kind": "NetworkChaos", "name": "sb-partition-catalog-mongo-1a2b3c4d", "spec": {…}},
  "targets": ["shop/catalog-…"],
  "timeline": {"planned_at": "…", "injected_at": "…", "fault_removed_at": "…", "recovered_at": "…",
               "time_to_recover_seconds": 74.2},
  "steady_state_before": {…}, "steady_state_after": {…},
  "impact": {"gateway_5xx": 31, "gateway_requests": 1102, "peak_p95_ms_by_service": {…}, …}
}
```

### A small, fixed vocabulary
`fault_type` ∈ {pod_crash, network_latency, network_partition, cpu_saturation, bad_deploy} (`bad_deploy` added in 3.3, see [17](17-rollouts-and-rollbacks.md)). `root_cause_service` ∈ {gateway, cart, catalog}. A fixed vocabulary makes grading exact: "did the agent name the right type and service?" rather than fuzzy text matching.

### Keeping the answer key secret
The agent will query Prometheus, Loki, Tempo and Kubernetes, but **never** `sre_bench`. Separate database now; separate MongoDB user (without access) when the agent is built. Leaking the answer key into the agent's context would make every benchmark meaningless.

## How Pagerless uses it
- **Phase 4.4 (first eval):** inject → agent diagnoses → compare with `ground_truth.fault_type` / `root_cause_service`.
- **Phase 9 (SRE-Bench):** hundreds of runs; MTTD = agent's detection time − `timeline.injected_at`; MTTR uses `recovered_at`; accuracy from the vocabulary match.
- **Impact** sorts runs by difficulty: "no customer impact" scenarios (pod-kill) test whether the agent stays quiet.

## Common mistakes
- **Recording after the fact** (or from memory): a crash mid-run leaves no answer.
- **Injecting into an unhealthy system:** the symptoms aren't caused by your fault.
- **Predictable timing:** the agent could learn "something breaks 30 s after start".
- **Free-text answers:** ungradable. Use a vocabulary.
- **The answer key reachable by the system under test.**
- **No cleanup guarantee:** a crashed runner leaves faults running (we use `finally` plus a `cleanup` command).

## Interview questions
1. Why record ground truth *before* injecting the fault?
2. Why gate on steady state before each run?
3. How would you prevent the AI under test from cheating?
4. What does the jitter protect against?

<details><summary>Answers</summary>

1. So that even if the runner crashes or the injection fails, there's a record of what was attempted; a missing record would silently corrupt the benchmark.
2. If the system is already degraded, the observed symptoms aren't caused (only) by the injected fault, so the "correct answer" would be wrong and impact numbers meaningless.
3. Keep the answer key in a store the agent can't access (separate database and credentials), don't put scenario names in Kubernetes objects it can read (or treat them as part of the test), and grade only against the stored key.
4. Predictability: a detector could "learn" that faults always start N seconds after a run begins, instead of learning to detect the fault itself.
</details>
