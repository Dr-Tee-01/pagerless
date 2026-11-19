# 34 — Closed-loop remediation: act, verify, undo

## In one sentence
An automated fix isn't finished when the command succeeds: **measure what users feel before and after, and undo the change if it made things worse**. And make that promise survive the fixer crashing half-way.

## Analogy: a thermostat (and a nurse)
| Pagerless | Thermostat / nurse |
|---|---|
| Health before | Room temperature now / vitals before a new drug |
| The action | Heating on / the first dose |
| Settle 60 s | Wait for the room to warm / for the drug to act |
| Health after | Measure again |
| Worse → undo | Heating off / stop the drug |
| In-flight record | The chart note "dose given at 21:54, check at 22:00": the next shift sees it even if the first nurse went home |
| Playbook | Standing orders: which treatment for which diagnosis, written in advance, not improvised |

## How Pagerless does it (`remediate/health.py`, `guard.py`, `playbook.py`, `closed_loop.py`)
1. **Diagnosis → playbook (plain code).** bad_deploy → rollback; cpu_saturation → scale +1 (max 4); pod_crash → nothing (Kubernetes already replaced it); network, databases, confidence < 0.7 → a human. The LLM never names actions or arguments, so text in a log line can't steer *what* gets done.
2. **Guard** (concept 33): mode, risk rules, lock, budget.
3. **Health before** = the gateway's 5xx ratio and p95 over the last 60 s (what customers feel) + whether the target Deployment's pods are all Ready.
4. **Act**, and **write an in-flight record** in Redis first.
5. **Settle 60 s, then health after** over the next 60 s, so the window only contains the new pods (scrapes every 30 s; a rate needs 2 samples).
6. **Compare** with relative AND absolute thresholds: errors ≥ 1 % and > 2× (or +2 points); p95 ≥ 0.5 s and > 1.5× (or +0.3 s); pods not Ready. 0.1 % → 0.3 % is "tripled" but nobody would page for it.
7. **Worse → undo inside the same lock**: scale back, roll back to the previous revision, uncordon. A restart can't be undone → "failed", escalate now. A rollout that never finishes (crashing new pods) → undo from the recorded plan.
8. **Clear the in-flight record.**

## The lesson that shaped step 8.3: verification must survive the verifier
The first live run of the "bad fix" demo: the change was applied, then the Mac's container VM froze; the process doing the verification hung for 46 minutes and died. The bad release served errors for **8 hours** and nothing noticed, because the "check and undo" lived only in that process's memory.

Fix: write "acting now on X" to Redis *before* acting, clear it after verifying. A record whose owner no longer holds the lock = a process that died mid-action → every new request is refused and escalated until a human checks X and runs `resolve`. (Real systems go further: a separate watchdog that verifies or reverts by itself. Pagerless chooses "stop and ask" because an unverified state is exactly when automation knows least.)

## Common mistakes
- Declaring success when `kubectl` returns 0 (the rollout may be stuck; the new version may be broken).
- Measuring "after" too early (the window still contains the old pods) or with too short a window (one scrape).
- Purely relative thresholds (noise looks like disaster) or purely absolute ones (a 10× slowdown of a fast service is missed).
- Undo that isn't an undo (a restart can't be reverted: plan for escalation).
- Verification state only in memory (crash = silent).
- Letting the LLM choose actions directly.

## Interview questions
1. Why wait before measuring "after", and why use a window that starts after the action?
2. Which actions can't be undone, and what do you do instead?
3. Your remediation process crashes right after changing production. How does your system notice?

<details><summary>Answers</summary>

1. The change takes time to roll out, and metrics are sampled every 30 s; a rate over a window that still includes the old pods mixes before and after. Waiting 60 s, then measuring the next 60 s, judges only the new state.
2. A restart (the old pods are gone), anything that deleted data, anything external (an email sent). Plan them as "escalate if worse", and require more autonomy-level caution for them up front.
3. Before acting it writes a durable in-flight record (Redis here); after verifying, it deletes it. Any later request that finds a record whose owner no longer holds the lock knows an action was never verified, refuses to act, and escalates until a human resolves it.
</details>
