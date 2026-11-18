# 0033 — Guardrails: per-action autonomy, one lock, an hourly budget, a kill switch, rollback memory in the cluster

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 8.2: before the agent may trigger the 8.1 actions (8.3), decide when they may run without a human, and make sure unsafe ones are refused and escalated.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Autonomy | **Modes observe / approve / auto + per-action risk rules** (auto / approve / never) | One global switch | "Add capacity" and "drain a node" deserve different trust |
| Concurrency | **One Redis lock for the whole shop** (`SET NX PX`, compare-and-delete) | Per-target locks | A drain touches many Deployments; one at a time is simple and enough for 6 services |
| Rate | **≤ 3 actions/hour, ≤ 1 per target per 10 min**, one Lua script | No limit; app-side counting | Stops loops; atomic; the cooldown leaves room for verification (8.3) |
| Stop | **Kill switch key**, beats approvals | Scale the agent to 0 | Instant, from any shell, no redeploy |
| Approvals | **Pending in Redis (30 min TTL), re-planned on approval**, cooldown/budget still apply | Execute the stored plan | The world changes; approval ≠ bypass |
| Bad-rollback protection | **`pagerless.dev/rolled-back-from` annotation written by our rollbacks → never**; re-activation guess → approve | History heuristics only | The history can't tell a rollback from a re-release (seen live) |
| Escalation | **Redis list + live page + audit file** | Email/Slack | Local project; a real pager later |
| Operator path | **`remediate scale/restart/…` stays unguarded** (a human at the keyboard); the agent will only get `request` | Guard everything | Humans need a way to act when the guard (rightly) refuses |
| State | **Local compose Redis db 4** | The shop's Redis | Never mix the control plane with the system it controls |

## Decision
As above.

## Consequences
- ✅ Live: auto scale-up done; scale-down/1-replica restart/drain pending; approval blocked by the cooldown; lock race won by one process; 4th action refused by the budget; kill switch; fence refusal; a second rollback to the bad image refused in every mode.
- ⚠️ Memory covers only rollbacks done by Pagerless; the runner's `rollout undo` is still only a guess.
- ⚠️ Budget resets are manual (`DEL pagerless:guard:actions`, an operator decision).
- ⚠️ The operator CLI bypasses the guard by design.
