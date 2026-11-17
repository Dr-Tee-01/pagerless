# 15 — Chaos engineering with Chaos Mesh: CRDs, blast radius, fingerprints

## In one sentence
**Chaos engineering** means breaking a system *deliberately, precisely and safely* to learn how it fails before real failures teach you. **Chaos Mesh** does it inside Kubernetes: you describe a failure as a small YAML object (kill a pod, delay a network, partition two services, burn CPU), it injects it, and removes it automatically when the duration ends.

## Analogy: a fire drill
| Chaos engineering | Fire drill |
|---|---|
| Experiment (PodChaos, NetworkChaos…) | "Smoke in room 3, 10:00–10:02" |
| `mode: one` / `all`, selector | Which rooms |
| `duration` | When the drill ends, automatically |
| **Blast radius** | How much of the building the drill can affect |
| **Namespace filter** (`enableFilterNamespace`) | The drill can never set off sprinklers in the server room |
| Steady state / hypothesis | "Everyone is outside within 3 minutes" |
| Observability | The people timing the evacuation |
| Fingerprint | What *this* kind of incident looks like on the timers and cameras |

## How it works

### The loop
1. **Steady state:** define normal (gateway error rate ≈ 0, p95 ≈ 20 ms).
2. **Hypothesis:** "If one catalog pod dies, customers see no errors."
3. **Inject** the smallest failure that tests it (`mode: one`, a short `duration`).
4. **Observe** metrics, logs and traces (`chaos/observe.py` gives the PEAK of each signal versus its baseline).
5. **Learn and fix**, then repeat. (Experiment 3 found a real timeout bug.)

### Chaos Mesh pieces
- **Experiments are CRDs** (custom Kubernetes object types): `kubectl apply -f`, `kubectl get networkchaos`, `kubectl delete`. They live in git like any manifest.
- **controller-manager** decides what to inject where and when; **chaos-daemon** (privileged, one per node) does it: `tc netem` inside a pod's network namespace for delay/loss/partition, stress processes inside a pod's cgroup, killing containers.
- **Runtime matters:** kind nodes run containerd, so `chaosDaemon.runtime: containerd` + `socketPath: /run/containerd/containerd.sock` (the chart defaults to Docker).
- **Status conditions:** `Selected`, `AllInjected`, `AllRecovered`, `Paused`; `.status.experiment.desiredPhase` becomes `Stop` when the duration ends.

### The experiments we ran (and their fingerprints)
| Experiment | YAML | What happened | Fingerprint |
|---|---|---|---|
| **pod-kill** one catalog pod | `PodChaos action: pod-kill, mode: one` | Replaced; **0 customer errors**, latency flat | A **new pod** (not a restart!), brief startup CPU throttling (12.5%) |
| **+300 ms delay** on catalog | `NetworkChaos action: delay` | p95 catalog **959 ms**, cart 952, gateway **1,968**; ~no errors | Latency up across the call chain, **errors flat**. Trace: catalog's *MongoDB span* looks slow (the delay is on catalog's packets, so MongoDB is innocent); the caller sees more delay than the callee measures |
| **Partition** cart ↔ redis | `NetworkChaos action: partition, target` | cart unready in 19 s; Redis `TimeoutError` (not DNS); 502/504 at the gateway | **Rate limiter NOT fail-open** (the gateway still reaches Redis), so it's a *link* problem, not "Redis down" |
| **CPU stress** one gateway pod | `StressChaos cpu workers: 2` | That pod **99.6% throttled**, its twin 0%; gateway p95 ~4× | Saturation only (USE), no errors |
| **Fence test** on Grafana | `PodChaos` in `observability` | `Selected=False`, "no pod is selected"; Grafana untouched | The namespace filter works |

### Blast radius
- `mode`: `one`, `all`, `fixed` (n pods), `fixed-percent`, `random-max-percent`.
- **Selector** scopes by namespace and labels; **target** (network) scopes the other end of a link.
- **`duration`**: auto-recovery, so a forgotten experiment can't break things forever.
- **Namespace fence**: experiments may only select pods in annotated namespaces (`chaos-mesh.org/inject: enabled` on `shop` only). Even a typo can't hit monitoring.

### Chaos found a real bug: retry budgets vs timeout layering
cart's Redis client (from step 1.2) used 2 s timeouts × 4 attempts, built to survive **restarts**. Under a **partition** that meant ~10 s of waiting, longer than the gateway's 3 s budget for cart. The gateway answered **504 "cart timed out"**, blaming the wrong service. Fix: 0.5 s timeouts × 3 attempts ≈ 1.7 s < 3 s, plus a test that guards the budget. **Retries multiply waiting; the whole retry budget must fit inside the caller's timeout.**

## How Pagerless uses it
- Phase 3.2's **scenario runner** wraps these experiments, records **ground truth** (what, where, when) and resets the shop.
- Each experiment's **fingerprint** is a labelled example of a failure type: exactly what the agent (Phase 4) and the detectors (Phase 6) are built and graded against in SRE-Bench (Phase 9).
- The traps here are the agent's hardest tests: "MongoDB looks slow, but it's the network"; "pod killed, but no restart counted".

## Common mistakes
- **Starting too big** (`mode: all` on everything). Begin with `one` and a short duration.
- **No namespace fence**: an experiment selects pods you didn't mean to touch.
- **Experimenting without observability**: you learn nothing.
- **Overlapping experiments, or no cool-down**: the next "baseline" still contains the last incident (it happened to us).
- **Forgetting the runtime setting**: experiments report success but inject nothing.
- **Only watching error rates**: delay and CPU stress produced almost no errors.

## Interview questions
1. What is chaos engineering, and how is it different from just breaking things?
2. How do you limit the blast radius of an experiment?
3. You add 300 ms of delay to a service. Why might its *database* spans look slow?
4. Chaos testing shows the gateway returning 504 "cart timed out" when Redis is unreachable. What's wrong, and how do you fix it?
5. Why does a killed pod not show up as a restart?

<details><summary>Answers</summary>

1. A disciplined experiment: define steady state, form a hypothesis, inject a controlled, minimal, time-boxed failure, observe, and learn/fix. Blast radius is limited, recovery is automatic, and it's done to find weaknesses before real incidents do.
2. Selector scope (namespace + labels), `mode: one`/fixed percentages, short `duration`s, namespace allow-lists (Chaos Mesh's filter), running in non-production first, and an abort button (delete or pause the experiment).
3. Network delay applies to the service's own outgoing packets, including its queries to the database. The DB client span measures send → reply, so it includes the delay even though the database itself is fast.
4. Timeout layering is broken: cart's total Redis retry budget (timeouts × attempts + backoff) exceeds the gateway's timeout for cart, so the gateway gives up first and misattributes the failure. Bound cart's retry budget below the caller's timeout (shorter timeouts, fewer retries) and test it.
5. A pod-kill deletes the pod; the ReplicaSet creates a **new pod** with a new name and a restart count of 0. Restarts count container restarts *within the same pod* (crashes, OOMKills, liveness failures).
</details>
