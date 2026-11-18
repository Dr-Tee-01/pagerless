# 030 — Remediator: four actions, three fences

**Date:** 2026-11-18 · **Roadmap step:** 8.1 · **Branch:** `step/8.1-remediator` · **Who ran it:** Claude ran every command; all logged below · **LLM:** none (no quota used)

## 🗺 You are here
```
✅ Phase 7: smarter agent (traces, RAG, live view)
▶ Phase 8: safe remediation → M5 "fixes itself, safely"
   ✅ 8.1 remediator: rollback / restart / scale / drain, nothing else   ← this entry
      8.2 guardrails: locks, budgets, observe/approve/auto
      8.3 verify & auto-revert
      8.4 postmortems
```
**Analogy:** a locksmith with a company key card. The job sheet lists four kinds of jobs (code), the card opens only certain doors (RBAC), and a guard at each door checks what you carry in (admission policy). Before any job you can describe it to the guard and hear "that would be allowed" without touching anything (dry run).

## 🎯 Goal
Allow-listed actions: rollback, restart, scale, drain. Done when: the agent can only do those 4 things (verified).

## 🧠 Concepts learned
- **Least privilege for automation: three fences, RBAC limits, ValidatingAdmissionPolicy + CEL, server-side dry runs, eviction vs delete, PodDisruptionBudgets, rollback renumbering** → [concepts/32-least-privilege-automation.md](../concepts/32-least-privilege-automation.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `k8s/pagerless/remediator-rbac.yaml` | ServiceAccount `pagerless-remediator` (separate from the read-only agent); Role in `shop`: read Deployments/ReplicaSets/pods, `patch` only the 6 named Deployments and their `scale`, `create pods/eviction`; ClusterRole: `patch` only the 2 worker nodes |
| `k8s/pagerless/remediator-policy.yaml` | 3 ValidatingAdmissionPolicies (Deployments, `deployments/scale`, Nodes), only for the remediator's username, `failurePolicy: Fail` |
| `k8s/shop/pdb.yaml` | PodDisruptionBudgets `maxUnavailable: 1` for gateway, cart, catalog |
| `pagerless/src/pagerless/tools/kube.py` | `for_service_account(name)`, `patch()` (strategic/merge/JSON patch), `post()`, `dry_run=True` → `?dryRun=All` |
| `pagerless/src/pagerless/remediate/actions.py` | `Remediator`: `rollback`, `restart`, `scale`, `drain` (+ `uncordon`), each returns a `Result` (before/after/notes); `Refused` for the code fence |
| `remediate/__main__.py` | CLI + `verify` (25 attempts as the remediator, all dry runs) + audit log `reports/actions.jsonl` |
| `pagerless/tests/test_remediate.py` | 6 tests on a fake API: refusals, rollback target + warning, drain waits for a Ready replacement |
| ADR-0032, concept 32 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git checkout -b step/8.1-remediator`; read `k8s/pagerless/*.yaml`, `tools/kube.py` | How the agent logs in today | Own read-only ServiceAccount, short-lived token via `kubectl create token` |
| 2 | `kubectl -n shop get deploy,sts -o custom-columns=…` (quoted: zsh globs `[*]`); pods by node; `kubectl -n shop rollout history deploy/catalog` | What can be changed, where it runs | 6 Deployments `pagerless/*`, mongo on worker2, redis on worker; history ends `30 release 0.10.2`, `31 release 0.10` |
| 3 | `kubectl -n shop get deploy <each> -o jsonpath=…runAsNonRoot…` | Does the policy match today's specs? | all `true`, no ServiceAccount set, one container each |
| 4 | `kubectl apply -k k8s/pagerless --dry-run=server`; same for `k8s/shop` | Preview | remediator objects "created"; **mongo/redis "configured"** |
| 5 | `kubectl diff -k k8s/shop` | Would the databases restart? | Only the 3 PDBs differ: the StatefulSet "configured" is a no-op report |
| 6 | `kubectl apply -k k8s/pagerless`; `kubectl apply -k k8s/shop`; `kubectl -n shop get pdb` | Apply | created; PDBs `ALLOWED DISRUPTIONS 1`; mongo/redis untouched (same pods, same restarts) |
| 7 | `kubectl get validatingadmissionpolicy … -o jsonpath='{.status}'` | Did the CEL compile? | **typeChecking errors**: one policy for Deployments + Nodes → `undefined field 'replicas'` on Node, `'taints'` on Deployment |
| 8 | `kubectl auth can-i …` matrix for both identities | RBAC check | as designed, except `create pods/eviction` → "no" (wrong syntax) |
| 9 | `kubectl auth can-i create pods --subresource=eviction -n shop/kafka …` | Correct syntax | shop yes, kafka no, agent no, exec no |
| 10 | Rewrite as 3 policies; `kubectl delete validatingadmissionpolicy(binding) pagerless-remediator-limits`; apply; read `status.typeChecking` | | `{}` for all three: clean |
| 11 | `kubectl -n shop get rs -l app=catalog -o json \| python3 …` | How revisions are numbered | current rev 31 = 0.10 with `revision-history 25,27,29`; rev 30 = 0.10.2: "one back" = the bad release |
| 12 | `uv run python -m pagerless.remediate verify` | **The done-when test** | **25/25 as designed**: 5 allowed, 9 refused by RBAC, 8 by admission (each naming its policy), 3 by code; rollback plan 31 (0.10) → 30 (0.10.2) with ⚠️ warning |
| 13 | `kubectl … replicas, revision`; worker2 `unschedulable`; `impact.sh 300` | Dry runs changed nothing? | 2 replicas, rev 31, not cordoned; 0 of 3,407 requests failed |
| 14 | `remediate scale catalog 3`, then `2` | Real action 1 | 11 s, **0 errors** |
| 15 | `remediate restart cart` | Real action 2 | 15 s, revision 4 → 5 same image, **0 errors** |
| 16 | `kubectl -n shop set image deploy/catalog catalog=pagerless/catalog:0.10.2` + annotate `release 0.10.2` (operator) | A bad release to fix | rolled out, all checks green |
| 17 | 50 s later: `impact.sh 60`; `remediate rollback catalog --dry-run` | Damage + plan | **92 of 476 requests failed (19 %)**; plan 32 (0.10.2) → 31 (0.10) ✅, ⚠️ warning (false alarm: a re-release, not a rollback) |
| 18 | `remediate rollback catalog`; 65 s later `impact.sh 60`; `rollout history` | Real action 3 | 14 s; **0 of 811 failed** afterwards; history `33 pagerless rollback to revision 31 (pagerless/catalog:0.10)` |
| 19 | `remediate drain pagerless-worker --dry-run` | Plan | redis-0 stays; 5 stateless pods to evict |
| 20 | `remediate drain pagerless-worker`; `uncordon`; `impact.sh` | Real action 4 | 0 errors, but **"took 0 s"**: all 5 evictions at once, "after" still listed them → bug |
| 21 | Fix (`_wait_replaced`, `_alive`), `tests/test_remediate.py`; `uv run pytest -q` | | 76 passed, 1 skipped |
| 22 | `remediate drain pagerless-worker2`; `uncordon`; `impact.sh` | Real action 4, fixed | 9 pods one by one, each replacement Ready after 6–8 s, 62 s in all; mongo-0 stays; **0 of 2,232 failed** |
| 23 | `remediate restart gateway/cart/catalog`; pods by node; `wc -l reports/actions.jsonl` | Rebalance after the drains | each 2-replica service on both workers; 11 audit lines |
| 24 | `impact.sh 240`; pods; nodes; `pmset -g batt` | Health | 0 of 3,404 failed; all Running/Ready; battery 75 % (unplugged) |
| 25 | `./scripts/check-secrets.sh`; commit; merge | | exit 0 |

## 👀 What we observed, and what it means
**The fences work, and each catches what the others can't.** RBAC refused deleting, creating, Secrets, exec, StatefulSets, other namespaces and the control plane. But RBAC said *yes* to "patch catalog", and the admission policy then refused the dangerous patches: an outside image, 10 replicas, 0 replicas, root, a sidecar, host network, node labels and taints. The code refused what's out of bounds before sending anything. All 25 attempts ran as dry runs: the shop never noticed.

**Real actions cost nothing on this shop**: 0 failed requests for scale, restart, rollback and two drains, thanks to 2 replicas, preStop sleeps and the disruption budgets. The rollback ended an error spike (19 % failing) in 14 s.

**Rollback is subtler than "go back one".** After the 7.2 eval, catalog's previous revision was the bad 0.10.2, because rollbacks renumber revisions. The remediator picks the newest earlier revision with a different image and shows it before acting. My warning heuristic ("current version was active before") fired on catalog's legit rollback too: the history can't tell a rollback from re-releasing an old image. So the plan is information for an approver (8.2), and the real safety is checking health afterwards (8.3).

**The drain bug is a classic.** "Wait until the Deployment is available" passed instantly after an eviction, because the evicted pod keeps serving during its preStop sleep and still counts. Evicting 5 pods at once happened to be harmless (different services, 2 replicas), but on a service with both pods on that node it would have been an outage. Fix: wait for what you need, N Ready pods that aren't terminating. A test now covers it.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| `kubectl get … custom-columns=…[0]…` → `no matches found` | zsh treats `[0]` as a file glob | Quote the argument |
| Policy `typeChecking` errors | One policy matched Deployments and Nodes; every expression is checked against every kind | One policy per kind |
| `can-i create pods/eviction` → no | Subresources need `--subresource=eviction` | Correct syntax → yes |
| `apply` said mongo/redis "configured" | A no-op re-apply report for StatefulSets | `kubectl diff` first: only the PDBs differed |
| Drain evicted everything at once | Deployment status counts the terminating pod as available | Wait for Ready, non-terminating replacements |
| Rollback warning on a legit rollback | Re-releasing an old image reuses its ReplicaSet (looks like a rollback) | Kept as a warning, not a refusal; health check in 8.3 |

## 🤔 Decisions made
- [ADR-0032](../decisions/0032-remediator.md): separate identity, RBAC with resourceNames, 3 admission policies, allow-list code, dry runs, a drain that leaves StatefulSets, PDBs, an audit log.

## ✅ Check your understanding
1. RBAC already limits the remediator to `patch deployments/catalog`. Why add an admission policy?
2. Why does the drain leave mongo and redis where they are?
3. After a rollback, why can "the previous revision" be the bad release?

<details><summary>Answers</summary>

1. RBAC can't see inside the patch: permission to patch catalog is permission to change its image to anything, run it as root or add a container. The policy checks the content of the change.
2. Their data is on that node's local disk (local-path volumes). Evicted, they couldn't start anywhere else: the database would be down until the node is back. Cordoning still keeps new pods off the node.
3. A rollback re-activates the old ReplicaSet and gives it a new, higher revision number. The release you just left now has the second-highest number, "one back".
</details>

## 💼 Interview talking points
- "My remediator has three independent fences: its code exposes four actions, RBAC limits verbs and named objects, and a ValidatingAdmissionPolicy written in CEL limits what a change may contain, which RBAC can't. A `verify` command proves 25 cases with server-side dry runs."
- "I found a drain bug live: after an eviction the Deployment still looks fully available because the old pod keeps serving during preStop. The fix was to wait for N Ready, non-terminating pods."
- "Rollbacks renumber revisions, so after one fix 'go back one' redeploys the bug. My remediator shows the target image in a plan before acting."

## ❓ Open questions / revisit later
- Tell a rollback from a re-release (record our own actions in the audit log and use that).
- Spread constraints (`topologySpreadConstraints`) so pods rebalance by themselves after a drain.
- Network storage would let drains move the databases.

## ⏭ Next step
8.2 — Guardrails: Redis locks (one action per target at a time), an action budget, and autonomy levels observe / approve / auto. Unsafe actions refused and escalated.
