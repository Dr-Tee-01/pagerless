# 05 — Kubernetes basics: cluster, nodes, pods, Deployments, Services

## In one sentence
**Kubernetes** is a manager for containers: you describe what you want ("3 copies of hello, reachable at one address"), and it keeps reality matching that description, restarting, replacing and spreading containers on its own.

## Analogy: a restaurant manager
| Kubernetes | Restaurant |
|---|---|
| **Cluster** | The whole restaurant |
| **Node** | A kitchen (a computer). We have 1 office + 2 kitchens |
| **Control plane** | The manager's office: remembers the orders, gives instructions, doesn't cook |
| **Worker node** | A kitchen where cooking actually happens |
| **Pod** | One cook at a station (a running copy of our app, usually one container) |
| **Deployment** | The standing order: "always have 3 cooks making hello" |
| **ReplicaSet** | The manager's checklist for one version of the recipe: "3 cooks on recipe v0.1" |
| **Service** | The front counter: customers order at one place and don't care which cook makes it |
| **Namespace** | A section of the restaurant (playground, shop…) to keep things apart |
| **kubectl** | Your phone line to the manager's office |

## How it works

### Desired state vs actual state (the core idea)
You never say "start a container". You **declare desired state** in YAML (`replicas: 3`) and `kubectl apply` it. Controllers in the control plane run a loop all the time:

```
   observe actual state ──► compare with desired state ──► act to fix the difference
          ▲                                                        │
          └────────────────────────────────────────────────────────┘
```
Pod crashed → actual is 2, desired is 3 → it starts a new pod. This **reconciliation loop** is why Kubernetes "heals itself". Pagerless (Phase 8) extends the same idea to problems Kubernetes *can't* fix alone, such as a bad version.

### The pieces of a cluster
- **Control plane** (our `pagerless-control-plane` node):
  - **API server:** the front door; every `kubectl` command talks to it.
  - **etcd:** the database holding desired state.
  - **Scheduler:** picks which node each new pod runs on (based on free CPU and memory, i.e. `requests`).
  - **Controller manager:** runs the reconciliation loops (Deployments, ReplicaSets…).
- **Worker nodes** (`pagerless-worker`, `pagerless-worker2`):
  - **kubelet:** the agent on each node that actually starts and stops containers and runs the probes.
  - **kube-proxy:** sets up the networking rules that make Services work.

### Deployment → ReplicaSet → Pods
```
Deployment "hello" (replicas: 3, image 0.1)
   └── ReplicaSet hello-abc123  (pods for image 0.1)
         ├── Pod hello-abc123-x1
         ├── Pod hello-abc123-x2
         └── Pod hello-abc123-x3
```
Change the image → the Deployment creates a **new ReplicaSet** and does a **rolling update**: start a new pod, wait until it's *ready*, stop an old one, repeat. Users see no downtime. **Rollback** (`kubectl rollout undo`) just scales the old ReplicaSet back up, which is why it's fast.

### Labels and selectors: how things find each other
Objects are linked by **labels**, not by name. The Deployment manages pods labelled `app: hello`; the Service sends traffic to pods labelled `app: hello`. Get a label wrong and the Service silently has **no endpoints**, a classic outage.

### Service: a stable address over changing pods
Pods come and go, and each new one gets a new IP. A Service gives one **stable DNS name** (`hello`, or `hello.playground.svc.cluster.local` in full) and **load-balances** across the pods that are *ready*.

### Probes: how Kubernetes knows a pod is healthy
| Probe | Question | If it fails |
|---|---|---|
| **readinessProbe** | "Can this pod take traffic right now?" | Removed from the Service (no traffic), **not** restarted |
| **livenessProbe** | "Is this pod still alive?" | The container is **restarted** |

### Requests and limits
- **requests:** what the pod *reserves*. The scheduler only places a pod where this much is free.
- **limits:** the ceiling. Too much CPU → slowed down (throttled). Too much memory → **killed (OOMKilled, exit 137)**, the failure from step 0.2's experiment and Phase 3's memory-leak scenario.
- Units: `50m` CPU = 50 millicores = 5% of a core. `64Mi` = 64 mebibytes.

### Getting images into kind
kind's nodes are separate containers with their own image storage; they can't see your Mac's Docker images. `kind load docker-image pagerless/hello:0.1 --name pagerless` copies the image into every node. That's why the manifest says `imagePullPolicy: IfNotPresent` (use the loaded copy, don't try to download it).

## How Pagerless uses it
- Everything (ShopVerse, observability, Kafka, Pagerless itself) runs as Deployments and Services in namespaces.
- **Self-healing covers crashes; Pagerless covers the rest.** Kubernetes restarts a crashed pod forever, but it can't tell that *version 0.2 is the reason*. Pagerless will read rollout history and ReplicaSets to say "this started with the new version" and run `rollout undo`.
- Probe failures, restarts, `OOMKilled` and `ImagePullBackOff` are exactly the signals the agent's `get_pods` / `describe_pod` tools will read.
- Two worker nodes let us test node failures (drain a node, Phase 9).

## Common mistakes
- **Selector and labels don't match:** the Service has no endpoints and requests fail.
- **No readiness probe:** traffic reaches pods before they're ready, giving errors during every deploy.
- **No limits:** one leaky pod can starve a whole node.
- **Using `latest` tags:** you can't tell versions apart or roll back reliably.
- **Forgetting `kind load`:** pods sit in `ErrImagePull` / `ImagePullBackOff` because the node can't find the image.
- **Thinking "Running" means "working":** a pod can be Running but not Ready. Check the `READY` column.

## Interview questions
1. What's the difference between a Pod, a ReplicaSet and a Deployment?
2. What happens, step by step, when you delete a pod managed by a Deployment?
3. How does a Service know which pods to send traffic to?
4. Readiness vs liveness probe: what's the difference, and what happens when each fails?
5. How does a rolling update avoid downtime, and how does a rollback work?
6. What happens when a container exceeds its memory limit? Its CPU limit?

<details><summary>Answers</summary>

1. A **Pod** is one running instance (one or more containers sharing network and storage). A **ReplicaSet** keeps N identical pods of one template running. A **Deployment** manages ReplicaSets over time: it creates a new one for each new version and handles rolling updates and rollbacks.
2. The pod is terminated. The ReplicaSet controller sees 2 pods instead of 3 and creates a new one. The scheduler picks a node, and that node's kubelet starts the container. Once the readiness probe passes, the Service starts sending it traffic.
3. Through its **label selector**: Kubernetes tracks the IPs of pods whose labels match and that are **Ready** (the Service's endpoints), and kube-proxy routes traffic to them.
4. **Readiness** = can it serve traffic now? On failure the pod is removed from Service endpoints but keeps running. **Liveness** = is it alive? On failure the kubelet restarts the container.
5. It creates new pods with the new version, waits until each is **ready**, then removes old ones, a few at a time (`maxSurge` / `maxUnavailable`), so serving capacity never drops to zero. A rollback scales the previous ReplicaSet back up and the new one down, using the same mechanism in reverse.
6. **Memory over limit** → the container is killed (`OOMKilled`, exit code 137) and restarted, and repeated kills lead to `CrashLoopBackOff`. **CPU over limit** → it's **throttled** (slowed), not killed.
</details>
