# 32 — Least privilege for automation: RBAC, admission policies, dry runs, evictions

## In one sentence
Give an automated fixer **one identity that can do exactly the allowed actions and nothing else**, enforced in three independent places (its own code, RBAC, an admission policy), and let every action run as a **dry run** first, so a human (or a later check) can see exactly what would happen.

## Analogy: a locksmith with a company key card
| Remediator | Locksmith |
|---|---|
| Its own code (allow-list) | The job sheet: "fix these four kinds of locks only" |
| RBAC | The key card: opens these doors (resourceNames) and no others |
| ValidatingAdmissionPolicy | The guard at each door, checking what you carry in: you may change a lock, not install a camera |
| Dry run | Describing the job to the guard, who says "that'd be allowed", without doing it |
| Eviction + PodDisruptionBudget | Moving furniture out of a room only if another room already holds one of each |

## The three fences (pagerless/remediate/, k8s/pagerless/remediator-*.yaml)
1. **Code.** Only `rollback`, `restart`, `scale`, `drain` (+ `uncordon`, drain's undo). Named targets (6 Deployments, 2 workers), replicas 1..4, refusals with reasons. A bug or a confused LLM can only call these functions.
2. **RBAC** answers *who may use which verb on which object*. `patch` only on `deployments/{gateway,cart,catalog,orders,payment,notifier}`, `patch` on the 2 workers, `create pods/eviction` in `shop`. No `delete`, no `create`, no Secrets, no `exec`, no StatefulSets, no other namespace.
3. **Admission (ValidatingAdmissionPolicy, CEL)** answers *what the change may contain*, which RBAC can't: "patch deployments/catalog" would otherwise allow `image: anything`, root containers, a sidecar. The policy, only for the remediator's username: images from `pagerless/`, replicas 1..4, still non-root, no new containers, same ServiceAccount, no host namespaces; on nodes only `spec.unschedulable`.

Why three? Each covers the others' blind spots: code can be bypassed by anyone holding the token; RBAC can't see inside a patch; a policy can't know which object is "a shop Deployment" by intent. Together: the token alone can't do harm, and the code alone can't be talked into harm.

### RBAC's limits (worth knowing)
- It only ALLOWS (no deny rules).
- `resourceNames` works for get/patch/delete, not for `list` or `create` (the name isn't known before).
- No field-level control: that's admission's job.
- Subresources are separate: `deployments/scale`, `pods/eviction`, `pods/exec`. Check them with `kubectl auth can-i create pods --subresource=eviction`, not `create pods/eviction` (which silently checks a resource that doesn't exist: "no").

### ValidatingAdmissionPolicy (GA since Kubernetes 1.30)
- Rules in CEL evaluated by the API server itself (no webhook pod to run or keep available).
- `matchConditions` limit it to some requests (here: one username), `failurePolicy: Fail` means "if I can't evaluate, refuse".
- The API server **type-checks** each expression against every kind the policy matches (`status.typeChecking`). One policy per kind keeps the checks meaningful.

## Dry runs: `?dryRun=All`
The request goes through authentication, RBAC, admission and validation, then nothing is stored. Perfect for "show me the plan" (step 8.2: approve mode) and for testing a fence without touching the shop: `python -m pagerless.remediate verify` runs 25 attempts this way.

## Evict, don't delete
An **eviction** is a polite delete that asks the PodDisruptionBudgets first (HTTP 429 = "not now"). A **PodDisruptionBudget** like `maxUnavailable: 1` means voluntary disruptions (drains, evictions) may take at most one pod of a service at a time. Crashes and chaos pod-kills ignore it: it only governs the polite path.

## Drain on this cluster
`drain` = cordon (no new pods here) + evict the stateless shop pods one at a time, **each only after a replacement is Ready**. StatefulSet pods (mongo, redis) stay: their data is on that node's disk (local-path), so evicting them means an outage until the node is back (journal 008). Real clusters with network storage can move them.

**Trap found live:** right after an eviction the Deployment still reports "2/2 available": the evicted pod keeps serving during its preStop sleep. Waiting for "rolled out" returned instantly and all evictions went out at once. Wait for what you need instead: N Ready pods that aren't terminating.

## Rollback isn't "go back one"
Kubernetes renumbers: rolling back to revision 24 makes it revision 31 (its old numbers go to `revision-history`). After a fix by rollback, "the revision before the current one" is the bad release you just left. Pagerless picks the newest earlier revision with a different image, shows it in the plan, and warns when the current version was active before. The warning also fires when someone simply re-releases an old image: the history can't tell a rollback from a re-release. The real safety net is checking health after the action (step 8.3).

## Common mistakes
- Reusing the diagnosing agent's identity for writes (one prompt injection away from changes).
- Trusting RBAC to limit *what* a patch changes.
- `kubectl delete pod` in automation (ignores disruption budgets).
- `rollout undo` without looking at what it will deploy.
- Testing a fence by trying the real thing on production. Use dry runs.

## Interview questions
1. Why isn't RBAC enough to keep an automated remediator safe?
2. What does `dryRun=All` run, and what does it skip?
3. Why does a drain evict instead of delete, and what does a PodDisruptionBudget add?

<details><summary>Answers</summary>

1. RBAC controls verbs on objects, not the content of a change. Permission to patch a Deployment is permission to change its image to anything or run it as root. An admission policy checks the content; the code limits what's even attempted.
2. Everything except storing: authentication, authorization (RBAC), mutating and validating admission (including policies), schema validation. Nothing is persisted, no controller reacts.
3. An eviction respects PodDisruptionBudgets: if taking the pod would break the budget, the API answers 429 and you wait. A delete just removes it. The budget turns "move pods off a node" into "move them without losing capacity".
</details>
