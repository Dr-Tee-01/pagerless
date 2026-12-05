# I built an AI on-call engineer, then built an exam it could fail

*Draft write-up of Pagerless (step 10.4). Numbers link to the build journal.*

At 3 a.m. an alert says "gateway error rate above 5 %". The on-call engineer opens Grafana, scrolls logs, checks what was deployed, follows a request through traces, and eventually finds that the network between two services is slow, or that a release broke something, or that nothing is wrong at all. Pagerless is my attempt to make a machine do that loop, and to measure honestly how well it does it.

## The system
- **A shop to break.** ShopVerse: six small FastAPI services with MongoDB, Redis and Kafka on a local Kubernetes cluster, with fake shoppers following a daily traffic curve.
- **Eyes.** Metrics, logs and traces for every request (Prometheus, Loki, Tempo via OpenTelemetry), also streamed to Kafka.
- **Detection without an LLM.** Seasonal baselines per time-of-day slot (a static threshold raised 71 false alarms on normal peaks; the baseline raised none), an Isolation Forest, and new-or-spiking log patterns. A correlator turns alert storms into incidents: a Redis outage's 91 alerts became one incident with Redis as the top suspect.
- **The agent.** Given only the symptom, an LLM investigates with eight read-only tools: pods, deploy history, events, PromQL, logs, traces, a service graph and runbooks. It returns a structured report: fault type, service, evidence, what it ruled out.
- **Hands, on a leash.** The LLM never chooses actions. A playbook in code maps a diagnosis to an action, a guard decides whether that action may run automatically, needs a human, or must never run, and a separate identity, fenced by RBAC and admission policies, makes the change. Health is measured before and after; a deliberately bad fix was undone automatically in 84 seconds.

## The exam
An agent demo always works on the scenario you rehearsed. So I built **SRE-Bench**: 12 fault scenarios (crashes, network delays and partitions, CPU starvation, bad releases), **red herrings** (an innocent restart two minutes before the real fault) and **negative tests** (an alert fires, nothing is wrong). The answer key lives where the agent can't read it, and the agent's tools filter out every trace of the chaos tooling, because I found two ways it could otherwise have read the answer.

Two baselines keep the numbers honest: "blame the last deploy" and "always give the most common answer". Every rate gets a 95 % confidence interval.

## What 36 runs said
- The agent got the root cause right **58 %** of the time (42–73 %); both baselines got 25 % (14–41 %). The intervals don't overlap, which is the only claim 36 runs can support.
- "Blame the last deploy" fell for **every** red herring; the agent ignored the innocent change 4 times out of 6.
- Bad releases: 6 out of 6.
- Its weakness was consistent, not random: it found the right *service* but confused *kinds of slowness*. A slowed network looked like a cut one (timeouts!) or like CPU (throttling counters always go up a little).

## The numbers I almost reported
Three of my first report's numbers were wrong in flattering ways, and finding them was the most useful part of the project:
1. **MTTR looked great**, until I noticed 7 of 8 "completed" repairs followed a wrong diagnosis: the guard allowed harmless scale-ups that fixed nothing. MTTR now counts only repairs after a correct diagnosis (that's 1).
2. **Detection looked weak**, because the benchmark ran for five days and telemetry is kept for two: runs without telemetry were scored as misses. They're now "not measured".
3. **"0 seconds to detect"** really meant "inside the detector's first 30-60 s window".

Same code, three batches: 5/14, 7/10, 9/12 correct. The first batch ran on an overloaded laptop. Small samples swing; intervals and recorded conditions are not optional.

## Iterating
The next version adds two general rules to the agent's method, never scenario hints: *a cut path fails nearly every call; a slow path lets most succeed and times out some*, and *CPU starvation means usage at the limit and throttling above its own baseline, while network slowness shows up as waiting in the caller's span*. The comparison runs on the same scenarios with the partition scenarios as controls, so a fix for one mistake can't silently create another.

## Takeaways
- Evaluate agents like you'd evaluate a forecaster: baselines, intervals, trick questions, and "nothing happened" days.
- Let the LLM diagnose; let code decide what's allowed to change production.
- The most valuable bugs were in my measurements, not in my agent.

*Code, journal and every command: this repository. Run it locally with `./scripts/k8s-up.sh` or the Helm chart.*
