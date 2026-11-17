# 17 — Rollouts and rollbacks: when the release itself is the bug

## In one sentence
A **rollout** replaces a Deployment's pods with a new version a few at a time; a **rollback** (`kubectl rollout undo`) brings back the previous version's pods; and a **bad deploy** is a new release that is broken, the most common real cause of incidents, which Pagerless must recognise ("it started right after a release") and undo.

## Analogy: a restaurant changing its recipe
| Kubernetes | Restaurant |
|---|---|
| Deployment | "The soup on the menu" |
| ReplicaSet (one per revision) | One recipe card, kept in a binder |
| Pod template hash | The recipe card's number |
| Rolling update (maxSurge 1, maxUnavailable 0) | Cook one pot with the new recipe; keep serving the old one until the new pot passes the taste test |
| Readiness probe | The taste test |
| Stuck rollout | The new pot keeps burning; customers still get the old soup, but the kitchen never finishes switching |
| `kubectl rollout undo` | Pull the previous card from the binder and cook that again |
| `change-cause` annotation | A note on the card: "changed 17 Nov, release 0.9.3" |

## How it works

### Revisions are ReplicaSets
Every change to a Deployment's **pod template** (image, env, resources…) creates a new **ReplicaSet** with a new `pod-template-hash` and a revision number (`deployment.kubernetes.io/revision`). Old ReplicaSets are kept, scaled to 0 (`revisionHistoryLimit`, default 10): that's what makes rollback instant: no rebuild, the old recipe is still in the binder.

```
kubectl -n shop rollout history deploy/catalog
REVISION  CHANGE-CAUSE
4         release 0.8
5         release 0.9
6         release 0.9.3
```
`kubectl rollout undo --to-revision=5` copies revision 5's template back; it becomes the **newest** revision (7), and revision 5 disappears from the list. The pods come from the **same ReplicaSet** as before (same template = same hash). Changing only labels/annotations does not create a revision.

### The rolling update (defaults: maxSurge 25%, maxUnavailable 25%)
With 2 replicas the percentages round to **maxSurge 1** (round up) and **maxUnavailable 0** (round down): start one new pod; only when it is **Ready** remove an old one; repeat. So what a bad release does depends on *whether its pods pass readiness*:

| Bad release | Passes readiness? | What happens | Customer impact |
|---|---|---|---|
| Crashes at startup | ❌ never | 1 new pod in CrashLoopBackOff; rollout **stalls**; both old pods keep serving; after `progressDeadlineSeconds` (600 s) the Deployment reports `Progressing=False, ProgressDeadlineExceeded` | ~none (the safety net works) |
| Fails some requests | ✅ (probes don't exercise the bug) | Rollout **completes**; all pods are the bad version | Errors on every replica |
| Leaks memory | ✅ at first | Rollout completes; memory climbs; **OOMKilled (exit 137)** → container restarts → climbs again | Errors around each restart; sawtooth memory graph |

**Lesson:** health checks only catch bugs they test. The worst releases pass them.

### change-cause and who did what
`kubernetes.io/change-cause` on the Deployment is copied onto the ReplicaSet of the **current** template. So **set the image first, then annotate**; annotating first relabels the *old* revision. (The old `kubectl --record` flag did this automatically and is deprecated.)

### StatefulSets are stricter (we hit this in the same step)
A StatefulSet with `podManagementPolicy: OrderedReady` **won't replace a pod that never becomes Ready**, even after you fix its spec: the update waits forever. The documented fix is a **forced rollback**: fix the spec, then delete the broken pod; it's recreated from the new revision. (Deployments don't have this problem.)

## How Pagerless uses it
- **Scenarios (step 3.3):** three bad catalog releases (0.9.1 leak, 0.9.2 errors, 0.9.3 crash) built from the same code with a build-arg; the runner rolls one out and records the answer key, then rolls back.
- **Detection (Phase 6):** "the symptom started within N minutes of a revision change" is one of the strongest signals there is. `kube_deployment_status_observed_generation`, ReplicaSet creation times and image labels tell you when releases happened.
- **Remediation (Phase 8):** `rollout undo` is the first safe action the agent will be allowed: reversible, fast, and well understood. It must check the previous revision is healthy, and never roll back past a schema change it doesn't understand.

## Commands
```bash
kubectl -n shop set image deploy/catalog catalog=pagerless/catalog:0.9.3        # release
kubectl -n shop annotate deploy/catalog kubernetes.io/change-cause="release 0.9.3" --overwrite
kubectl -n shop rollout status deploy/catalog --timeout=60s                      # wait (fails if stuck)
kubectl -n shop rollout history deploy/catalog                                   # revisions + change-cause
kubectl -n shop rollout undo deploy/catalog                                      # back one revision
kubectl -n shop rollout undo deploy/catalog --to-revision=5                      # back to a specific one
kubectl -n shop get rs -l app=catalog                                            # one ReplicaSet per revision
kubectl -n shop get pod <pod> -o jsonpath='{.status.containerStatuses[0].lastState.terminated.reason}'  # OOMKilled?
```

## Common mistakes
- **Trusting a "successful" rollout.** It only means pods passed readiness; error-spike and memory-leak releases roll out "successfully".
- **Mutable tags (`:latest`).** Rollback to "latest" brings back the same broken image; immutable version tags make every revision reproducible (our rule since step 1.5).
- **Annotating change-cause before the change** (relabels the old revision).
- **Waiting on a stuck rollout forever:** set `progressDeadlineSeconds` and alert on `ProgressDeadlineExceeded`.
- **Expecting a StatefulSet to self-heal after a spec fix** (needs the forced rollback).
- **Rolling back across a data migration:** the old code may not understand the new data.

## Interview questions
1. Why is a crash-on-start release usually harmless with a rolling update, while an error-spike release is not?
2. What actually happens in Kubernetes when you run `kubectl rollout undo`?
3. Your fix to a StatefulSet's memory limit didn't take effect; the pod is still crash-looping with the old limit. Why, and what do you do?
4. How would you tell, from telemetry alone, that an incident was caused by a deploy?

<details><summary>Answers</summary>

1. The new pod never becomes Ready, so with maxUnavailable 0 no old pod is removed: the rollout stalls and old pods keep serving. An error-spike release passes readiness (the probe doesn't exercise the failing path), so the rollout completes and every replica serves errors.
2. It copies the pod template of the previous (or named) ReplicaSet back into the Deployment, which becomes a new revision; the Deployment controller scales that ReplicaSet up and the bad one down with the normal rolling-update rules. No image is rebuilt.
3. With OrderedReady, a StatefulSet update waits for the current pod to be Ready before replacing it; a crash-looping pod never is, so the update never happens. Delete the pod (forced rollback) so it's recreated from the new revision.
4. The symptoms start right after a revision change (new ReplicaSet, new image tag), affect only the pods of the new ReplicaSet (or all once it's fully rolled out), and disappear after a rollback, with no infrastructure change (network, node, dependency) at that time.
</details>
