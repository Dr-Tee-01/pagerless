# 33 — Guardrails for automated actions: autonomy levels, locks, budgets, kill switches

## In one sentence
Permissions (concept 32) say what the automation *can* do; **guardrails** decide whether it *should* do it now: how much autonomy each action gets, one action at a time, a limited number per hour, a big red stop button, and every refusal handed to a human.

## Analogy: a trainee pilot with an instructor
| Guard | Cockpit |
|---|---|
| `observe` | The trainee says what they'd do; the instructor flies |
| `approve` | The trainee proposes, the instructor says "go" |
| `auto` | The trainee flies routine manoeuvres alone; anything unusual, they call the instructor |
| Risk rules | "Routine" = adds safety margin (more capacity); "unusual" = removes it |
| Lock | Only one hand on the controls |
| Budget + cooldown | Max 3 corrections an hour, then wait to see their effect |
| Kill switch | "My aircraft": the instructor takes over, everything stops |
| Escalation | The trainee radios what they wanted to do and why they didn't |

## How Pagerless does it (`remediate/guard.py`, local Redis db 4)
1. **Kill switch**: key `pagerless:guard:paused`. Refuses everything, approvals included.
2. **Plan** with a server-side dry run (concept 32). A fence says no → refused + escalated.
3. **Risk rules** → `auto`, `approve` or `never`:
   - scale up, rolling restart (≥ 2 replicas), clean rollback, uncordon → auto
   - scale down, restart with 1 replica, rollback with a warning, any drain → approve
   - rollback to an image *we* already rolled back from → **never** (refused in every mode)
4. **Mode** chosen by the caller: observe (record only), approve (always wait), auto (act if the rules allow).
5. **Lock first, then budget, then act.** `SET pagerless:guard:lock <id> NX PX 300000` (one remediation at a time; the TTL frees it if a process dies). Budget = sorted set of timestamps, checked and reserved in **one Lua script**: ≤ 3 per rolling hour, ≤ 1 per target per 10 min. Release with compare-and-delete (Lua): only the owner may unlock.
6. **Record** everything (`reports/guard.jsonl`); refusals and pending approvals go to `pagerless:guard:escalations` and the live page.

### Why the order "lock → budget"
If the budget were reserved first, a request that then loses the lock race would have used a slot for nothing. Tested with two processes racing.

### Why Lua for the budget
"Count, then add if under the limit" is read-then-write. Two processes could both read 2 and both add: 4 actions. A Lua script runs atomically inside Redis (same lesson as the cart's stock race, journal 005).

### Why only the owner may unlock
Lock TTL 5 min. If an action takes longer, the lock expires, someone else takes it, and the first process's plain `DEL` would remove the *second* process's lock. Compare-and-delete prevents that.

## Rollback memory: why the cluster can't tell you what's bad
A rollback re-activates an old ReplicaSet (new revision number). So does re-releasing an old image. From the history alone you can't tell "we went back from X" from "someone re-released Y". Pagerless therefore:
- **remembers in the cluster**: every rollback writes `pagerless.dev/rolled-back-from: {image: time}` on the Deployment (visible to every process, survives restarts). Image tags are immutable, so an image we removed is never auto-redeployed → `never`.
- **guesses** from re-activations, and only asks a human (⚠️ → approve).
- Found live: after restarts, "rollback" chose the bad release with no warning at all. That's what this memory closes.

## Common mistakes
- One global "on/off" instead of per-action autonomy (either useless or dangerous).
- A lock without a TTL (a crash locks you out forever) or with a TTL but a plain `DEL` (you delete someone else's lock).
- Budgets checked in application code without atomicity.
- Approval that skips the checks (the world changed since the request: re-plan on approval).
- Silently dropping refused actions: a refusal is information a human needs.

## Interview questions
1. Why do automated remediations need a budget and a cooldown, not just permissions?
2. What goes wrong if a lock is released with a plain `DEL`?
3. Why is "approve" re-planned instead of executing the stored plan?

<details><summary>Answers</summary>

1. Permissions say an action is allowed, not that repeating it helps. A confused agent can loop: restart, still broken, restart… The budget caps the damage, and the cooldown leaves time to see whether the last action worked.
2. If the action outlived the lock's TTL, another process may hold the lock now; `DEL` would free *its* lock and let a third action start in parallel. Compare-and-delete only removes the lock if it still holds your id.
3. Minutes may pass between request and approval; replicas, images or nodes may have changed. A fresh dry run checks the fences and the current state again; the approver approves the intent, not a stale patch.
</details>
