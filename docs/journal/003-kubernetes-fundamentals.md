# 003 — Kubernetes fundamentals

**Date:** 2026-11-17 · **Roadmap step:** 0.3 · **Branch:** `step/0.3-kubernetes` · **Who ran it:** Claude ran every command (new working mode: the user asked to expedite; every command is logged below)

## 🗺 You are here
```
✅ 0.1 Got the tools
✅ 0.2 Built a tiny app and packed it in a box (Docker)
✅ 0.3 Got a "manager robot" (Kubernetes) to run the boxes for us   ← this entry
   Phase 1: build the real shop app (ShopVerse) that we'll break later
```

## 🎯 Goal
Create a local 3-node Kubernetes cluster, run `hello` on it as 3 copies behind one address, and see Kubernetes' self-healing, load balancing, rolling updates and rollbacks, including what it **can't** fix on its own (the job Pagerless exists to do).

## 🧠 Concepts learned
- **Cluster, nodes, control plane, pods, Deployments, ReplicaSets, Services, namespaces, labels, probes, requests/limits, rolling updates, rollbacks** → [concepts/05-kubernetes-basics.md](../concepts/05-kubernetes-basics.md)
- **Desired state:** you describe *what you want* in YAML; Kubernetes keeps reality matching it (the reconciliation loop)
- **kubectl version skew:** kubectl is only supported within ±1 minor version of the cluster
- **Graceful shutdown race:** during a rollout, a pod can be told to stop before every node has stopped routing traffic to it. The fix is a `preStop` sleep

## 🛠 What we built
| File | What it does |
|---|---|
| `k8s/kind-cluster.yaml` | Blueprint: cluster `pagerless` = 1 control-plane + 2 workers |
| `k8s/playground/hello.yaml` | Namespace `playground` + Deployment `hello` (3 replicas, image 0.2, requests/limits, readiness + liveness probes, preStop 5 s) + Service `hello` (port 80 → 8000) |
| `docs/concepts/05-kubernetes-basics.md` | The lesson for this step |

## ⌨️ Every command, what it did, what it showed

### Setup
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `kind create cluster --config k8s/kind-cluster.yaml` | Created 3 Docker containers acting as Kubernetes nodes, started the control plane, installed networking (CNI) and storage, joined the 2 workers, and pointed kubectl at the new cluster (context `kind-pagerless`) | Done in **60 s**. Node image `kindest/node:v1.37.0` → **Kubernetes 1.37** |
| 2 | `kubectl version` | Compared kubectl's version with the cluster's | Client **1.33.9** (OrbStack's bundled copy) vs server **1.37.0**: `WARNING: … exceeds the supported minor version skew of +/-1` |
| 3 | `echo "$PATH" \| tr ':' '\n'` | Showed the order of folders the terminal searches for commands | `/opt/homebrew/bin` comes **before** `/usr/local/bin` (OrbStack's kubectl), so a Homebrew kubectl wins |
| 4 | `brew install kubectl` | Installed a current kubectl into `/opt/homebrew/bin` (OrbStack's copy left untouched) | **kubectl 1.37.2**; warning gone ✅ |
| 5 | `kubectl get nodes -o wide` | Listed the cluster's nodes | `pagerless-control-plane`, `pagerless-worker`, `pagerless-worker2`, all **Ready**, v1.37.0 |
| 6 | `docker ps --filter name=pagerless` | Showed the same 3 nodes as ordinary Docker containers | Proves "nodes" are just containers on the Mac |
| 7 | `kubectl get pods -n kube-system` | Listed Kubernetes' own system pods | etcd, kube-apiserver, kube-scheduler, kube-controller-manager (the control plane), coredns (name lookup), kube-proxy + kindnet (networking, one per node) |
| 8 | `kind load docker-image pagerless/hello:0.1 pagerless/hello:0.2 --name pagerless` | Copied both images from the Mac's Docker into every node (nodes can't see the Mac's images) | Loaded onto all 3 nodes |

### Run hello on Kubernetes
| # | Command | What it did | Result |
|---|---|---|---|
| 9 | `kubectl apply -f k8s/playground/hello.yaml` (image 0.1 at first) | Sent our desired state to the cluster | `namespace/playground created`, `deployment.apps/hello created`, `service/hello created` |
| 10 | `kubectl -n playground rollout status deployment/hello` | Waited until all copies were ready | **3/3 ready in 6 s** |
| 11 | `kubectl -n playground get deploy,rs,pods,svc -o wide` | Showed the whole chain | Deployment `hello` → ReplicaSet `hello-7d9c699464` → 3 pods (2 on `worker`, 1 on `worker2`); Service `hello` at ClusterIP `10.96.70.30`, port 80 |
| 12 | `kubectl -n playground exec <pod> -- python -c "...call http://hello/ 12 times..."` | From inside one pod, called the Service by name 12 times and counted which pod answered | **3 / 5 / 4** answers across the 3 pods: load balancing ✅ |
| 13 | `kubectl -n playground get endpointslices -l kubernetes.io/service-name=hello` | Showed the Service's list of ready pod addresses | 3 pod IPs (`10.244.x.x`) mapped to the 3 pod names |

### Break it
| # | Command | What it did | Result |
|---|---|---|---|
| 14 | `kubectl -n playground delete pod <pod>` | 💥 Deleted one copy | Replacement `q5ptr` created **within 4 s** on the other worker. It showed `0/1 Running` (running but **not ready yet**) until its readiness probe passed |
| 15 | `kubectl -n playground get events --sort-by=.lastTimestamp` | Showed what Kubernetes did, step by step | `Killing` (old pod) → `SuccessfulCreate` (ReplicaSet made a new pod) → `Scheduled` (placed on `pagerless-worker2`) |
| 16 | `kubectl -n playground scale deployment hello --replicas=5`, then `--replicas=3` | Changed the desired number of copies | 5 pods, then back to 3 |
| 17 | Edited the manifest (image `0.1` → `0.2`, `APP_VERSION` → `"0.2"`) + `kubectl apply` | **Rolling update** to version 0.2 | New ReplicaSet `hello-74d5c84b5d` (0.2) at 3, old one (0.1) scaled to **0**. `/info` → `{"version":"0.2"}` |
| — | (traffic counter run inside an old pod during #17) | Tried to count failed requests during the update | `command terminated with exit code 137`: the counter's pod **was replaced by the rollout itself**. Lesson: anything inside a pod dies when the pod is replaced |
| 18 | `kubectl -n playground run tester --image=pagerless/hello:0.2 --restart=Never --command -- sleep 3600` | Started a standalone **tester pod** (label `run=tester`, not part of the Deployment or Service) to measure traffic safely | Ready |
| 19 | `kubectl -n playground cp traffic.py tester:/tmp/traffic.py` | Copied a small script into the tester (calls `http://hello/health` every 0.1 s, counts OK/failed) | |
| 20 | `kubectl -n playground rollout restart deployment/hello` (measured) | Replaced all 3 pods one by one while traffic flowed | **217 OK, 3 failed** ❌, not zero downtime |
| 21 | Added `lifecycle.preStop.sleep.seconds: 5` + `kubectl apply` | Pods now wait 5 s before shutting down, so the Service stops routing to them first | |
| 22 | `rollout restart` (measured), ×4 | Re-tested | 369 OK / **2 failed**, then **0**, **0**, **0** failed (≈380 requests each) |
| 23 | `kubectl -n playground set image deployment/hello hello=pagerless/hello:9.9` | 💥 **Bad deploy:** a version that doesn't exist | New pod stuck in **`ImagePullBackOff`**; rollout `timed out waiting for the condition` |
| 24 | `kubectl -n playground describe pod <bad pod>` | Showed why it's stuck | `Failed to pull image "pagerless/hello:9.9"` … `ErrImagePull` |
| 25 | `kubectl -n playground rollout undo deployment/hello` | 🔧 **Rolled back** to the previous version | Back on `pagerless/hello:0.2`. **Traffic during bad deploy + rollback: 428 OK, 0 failed** |
| 26 | `kubectl -n playground rollout history deployment/hello` | Listed every revision | 10 revisions, but the labels were wrong for several (see below) |
| 27 | `kubectl -n playground delete pod tester` | Cleanup | |
| 28 | `docker stats --no-stream …` | Memory used by the cluster | control-plane 725 MiB + workers 238 + 195 MiB ≈ **1.2 GB** (budget was 2 GB) |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| Deleted pod replaced in 4 s, without being asked | **Self-healing:** the ReplicaSet saw 2 instead of 3 and fixed it |
| `0/1 Running` for a few seconds | Running ≠ ready. The readiness probe keeps traffic away until the app answers `/health` |
| Requests spread 3/5/4 across pods | The **Service** load-balances across ready pods |
| Rolling update: new ReplicaSet up, old one down to 0 (kept, not deleted) | The old ReplicaSet is kept so **rollback is instant** |
| 3 of 220 requests failed during a rollout, ~0 with preStop | A real **graceful-shutdown race**, fixed with a 5 s preStop sleep |
| Bad image → `ImagePullBackOff`, but **0 failed requests** | The rolling update protected users: old pods kept serving because the new one was never ready |
| …but the rollout **stayed stuck** until we ran `rollout undo` | **Kubernetes contains the damage but doesn't decide to roll back.** Detecting "the new version is broken" and undoing it is exactly what **Pagerless** will do |
| `rollout undo` warned about `last-applied-configuration` | The rollback changed the **cluster**, not our **YAML file**. If the file still said the bad version, the next `kubectl apply` would bring the bug back. A real fix must also update the source in git |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `WARNING: version difference between client (1.33) and server (1.37) exceeds the supported minor version skew of +/-1` | OrbStack bundles kubectl 1.33; kind 0.33 creates Kubernetes 1.37 | `brew install kubectl` (1.37.2); Homebrew's folder is first in PATH |
| Traffic counter died: `command terminated with exit code 137` | It ran inside a pod that the rollout replaced | Run test tools in a separate pod that isn't part of the Deployment (`tester`) |
| 3/220 requests failed during a rolling restart | SIGTERM and removal from the Service happen at the same time; for a moment, traffic still reaches a pod that stopped listening | `lifecycle.preStop.sleep.seconds: 5` |
| 2 failures in the first measured run after adding preStop | **Not explained** (errors weren't recorded in that run); 3 later runs had 0 failures | Open question: if it recurs, investigate with the debug script, which records the error type and time |
| Rollout stuck: `timed out waiting for the condition`, pod `ImagePullBackOff` | Image `pagerless/hello:9.9` doesn't exist | `kubectl rollout undo deployment/hello` |
| `rollout history` showed wrong CHANGE-CAUSE labels | The `kubernetes.io/change-cause` annotation is a hand-written note that gets copied into later revisions (restarts reused the old text) | Don't trust it as a record; Pagerless will track versions by **image tag** and rollout events instead |

## 🤔 Decisions made
- **kubectl comes from Homebrew** (1.37.2), not OrbStack's bundled copy → [ADR-0005](../decisions/0005-kubectl-from-homebrew.md)
- **`playground` namespace** for learning experiments, kept separate from ShopVerse (`shop`) later
- Every Deployment gets **readiness + liveness probes, requests + limits, and a preStop sleep** from now on

## ✅ Check your understanding
1. You delete a pod. Who notices, and who creates the replacement?
2. During the bad deploy, why did users see **zero** errors, even though the new version couldn't start?
3. Why do we still need Pagerless, if Kubernetes heals itself?
4. What does the `preStop` sleep fix?

<details><summary>Answers</summary>

1. The **ReplicaSet controller** (in the control plane) notices that actual (2) ≠ desired (3) and creates a new pod. The **scheduler** picks a node, and that node's **kubelet** starts the container. Once the **readiness probe** passes, the Service sends it traffic.
2. A rolling update only removes old pods when new ones are **ready**. The 9.9 pod never became ready, so the 3 old pods were never removed and kept serving.
3. Kubernetes fixes **crashes** (restart, replace) and **contains** bad deploys, but it doesn't **understand** problems: it won't conclude "version 9.9 is broken, roll back", spot a memory leak's cause, or tell a slow database from a slow app. Pagerless detects, diagnoses and makes those decisions.
4. A race during shutdown: the pod is told to stop at the same moment it's removed from the Service, and the removal takes a moment to reach every node. Waiting 5 s before stopping lets traffic drain away first, so no requests hit a pod that has stopped listening.
</details>

## 💼 Interview talking points
- "I measured downtime during rolling updates with a separate traffic-generator pod. I found 1–2% of requests failing from the SIGTERM/endpoint-removal race, and fixed it with a preStop sleep."
- "A bad image tag leaves a rollout stuck in ImagePullBackOff. The readiness gate protects users, but Kubernetes never rolls back on its own. That gap is what my AI SRE fills."
- "After an emergency `rollout undo`, the declarative source of truth must be fixed too, otherwise the next apply reintroduces the bug."
- "I hit kubectl version skew (1.33 client vs 1.37 server) and resolved it by fixing PATH precedence, not by removing the vendor's copy."

## ❓ Open questions / revisit later
- The unexplained 2 failed requests in one run after adding preStop (see above).
- `progressDeadlineSeconds` (default 600 s): after 10 minutes a stuck rollout is marked `ProgressDeadlineExceeded`, a signal Pagerless can watch for. Explore in Phase 3.
- OrbStack memory (~8 GB) and licensing, still open from 001.

## ⏭ Next step
**Phase 1 — 1.1 catalog + MongoDB:** the first real ShopVerse service, with a database.
