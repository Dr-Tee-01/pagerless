# 0032 — Remediator: four actions, a separate identity, three fences, dry runs first

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 8.1: the agent may start fixing things, but only rollback, restart, scale and drain, and that must be verified. The diagnosing agent reads untrusted text (logs, LLM output); whatever writes must be harder to misuse than "the LLM asked for it".

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Identity | **New ServiceAccount `pagerless-remediator`** | Give `pagerless-agent` write verbs | The reader never holds write rights; each token does one job |
| Limit targets/verbs | **RBAC with `resourceNames`** (6 Deployments, 2 workers), evictions only in `shop` | Namespace-wide patch | Least privilege; mongo/redis/other namespaces untouchable |
| Limit content | **ValidatingAdmissionPolicy (CEL)**, 3 policies, only for the remediator's username, `failurePolicy: Fail` | Admission webhook (Kyverno/Gatekeeper); none | Built into Kubernetes 1.30+, nothing to run; RBAC can't see inside a patch |
| Code | **Allow-list module** with bounds and refusals; no generic "apply this YAML" | A kubectl tool | The only thing an LLM could ever trigger |
| Preview | **Server-side dry run** for every action, `verify` command (25 checks) | Client-side diff | Exercises the real fences without changing anything |
| Drain | **Cordon + evict stateless shop pods one at a time, wait for a Ready replacement; StatefulSets stay** | `kubectl drain` semantics (evict all) | Local-path storage: moving mongo/redis = outage |
| Disruption | **PodDisruptionBudgets `maxUnavailable: 1`** for the 2-replica services | None | Evictions can never take both pods of a service |
| Rollback target | **Newest earlier revision with a different image, shown in the plan, warning if the current version was active before** | `rollout undo` (previous revision) | After a fix-by-rollback, "previous" is the bad release |
| Audit | **`reports/actions.jsonl`** (git-ignored) | None | Needed by 8.3 (revert) and 8.4 (postmortems) |

## Decision
As above. The LLM does not call these yet: 8.2 adds autonomy levels (observe / approve / auto), locks and budgets.

## Consequences
- ✅ Verified: 9 attempts refused by RBAC, 8 by admission, 3 by code, 5 allowed (all dry runs); live scale/restart/rollback/drain with 0 errors.
- ⚠️ The rollback warning can't tell a rollback from a re-release of an old image (false alarm seen live).
- ⚠️ Nodes holding mongo/redis can be cordoned but never emptied; a dead node still means a database outage (local storage).
- ⚠️ `orders`, `payment`, `notifier` have 1 replica: evicting them is a short gap (6 s seen) that no budget can prevent.
