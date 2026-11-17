# 10 — Kubernetes for a real app: StatefulSets, disks, ConfigMaps, Secrets, Jobs, hardening

## In one sentence
Running a real multi-service app on Kubernetes adds a few building blocks to the Deployments and Services from lesson 05: **StatefulSets + PersistentVolumes** for databases, **ConfigMaps** for settings, **Secrets** for passwords, **Jobs** for one-off tasks, a **NodePort** to reach it from outside, and **security contexts** to lock containers down.

## Analogy: the restaurant manager, now with a real restaurant
| Kubernetes | Restaurant |
|---|---|
| Deployment pod | A line cook: any cook can take any station; replace them freely |
| **StatefulSet** pod (`mongo-0`) | The head sommelier: has a **name** and **their own cellar**; a replacement must be "mongo-0" again and use *that* cellar |
| **PersistentVolumeClaim** (`data-mongo-0`) | The cellar key, assigned to that one person |
| **local-path PersistentVolume** | The cellar is **in one particular building**. The sommelier can only work there |
| **ConfigMap** | The notice board: opening hours, menu prices |
| **Secret** | The safe's combination, given only to staff who need it |
| **Job** | "Stock the cellar once before opening", repeated until it's done |
| **NodePort** | The street door |
| **drain / cordon / uncordon** | "Close this building for repairs, move everyone out" / "no new staff here" / "open again" |
| **securityContext** | Staff can't enter the vault, can't rewire the building, and wear visitor badges (non-root) |

## How it works

### StatefulSet vs Deployment
| | Deployment | StatefulSet |
|---|---|---|
| Pod names | random (`catalog-5c4c57586-9nrc7`) | **stable, ordered** (`mongo-0`, `mongo-1`) |
| Storage | shared or none | **one PVC per pod** from `volumeClaimTemplates`, reattached to the same-named pod |
| Use for | stateless apps | databases, queues (Kafka in Phase 5) |
We deleted `mongo-0`: it came back as `mongo-0`, on the same disk, with all 5,000 products.

### Headless Services
`clusterIP: None` → the DNS name `mongo` points **directly** at the pod's IP (plus `mongo-0.mongo` per pod). No load balancing is needed for a single database pod, and it's the standard pairing for StatefulSets.

### PersistentVolumes and the local-path trap
kind's default StorageClass (`standard`, `rancher.io/local-path`) creates the disk **as a folder on one node**. The PersistentVolume gets **node affinity**: the pod can only run on that node. When we **drained** that node, `mongo-0` went **`Pending`** for the whole 40 s ("didn't match PersistentVolume's node affinity") and the shop returned 503s. Real clusters use **network storage** (EBS, Persistent Disk, Ceph) that can follow the pod, or **replicated databases** (several pods on different nodes).

### ConfigMaps and Secrets
- **ConfigMap** `shop-config`: addresses, timeouts, rate limits. Injected with `envFrom`.
- **Secret** `mongo-credentials`, `redis-credentials`: random 48-character hex passwords from `scripts/k8s-secrets.sh`. **Never in git.** Injected with `secretKeyRef`.
- **Dependent env vars:** `MONGO_URL: "mongodb://$(MONGO_USER):$(MONGO_PASSWORD)@mongo:27017/?authSource=admin"`. Kubernetes fills in `$(VAR)` from variables defined *earlier* in `env`. (Hex passwords are URL-safe, so they can sit inside a URL.)
- **Secrets are base64-encoded, not encrypted.** Anyone who can read Secrets in the namespace can decode them. Protect them with RBAC, encryption at rest, or an external secret manager (Vault, cloud KMS).
- **Env vars are read once, at start.** Changing a ConfigMap does nothing to running pods. `kubectl rollout restart deployment/<name>` replaces them one by one (no downtime). (ConfigMaps mounted as *files* do update live, but the app must re-read them.)

### Jobs: retry until the world is ready
Kubernetes has no `depends_on`. The `seed` Job started before Mongo was ready, **failed twice, and succeeded on the third try** (`backoffLimit: 10`, `restartPolicy: OnFailure`). It's idempotent (`--if-empty`). Apps likewise just retry and report "not ready" until their dependencies appear.

### Reaching the shop from the Mac
`gateway` Service `type: NodePort`, `nodePort: 30080` → open on every node. kind's `extraPortMappings` (set **at cluster creation**) maps `127.0.0.1:8007` on the Mac → port 30080 on the control-plane node → kube-proxy → a gateway pod.

### Hardening our containers
```yaml
securityContext:               # pod level
  runAsNonRoot: true
  runAsUser: 10001
  seccompProfile: {type: RuntimeDefault}   # block unusual kernel calls
containers: [{securityContext: {
  allowPrivilegeEscalation: false,         # no sudo/setuid tricks
  readOnlyRootFilesystem: true,            # can't modify its own files
  capabilities: {drop: ["ALL"]}}}]         # no special kernel powers
volumes: [{name: tmp, emptyDir: {}}]       # the only writable place: /tmp
```
Verified: `touch /app/hack` → `Read-only file system`.

### Loading images into kind
- Our images (built for one platform) load with `kind load docker-image`.
- Public **multi-platform** images (`mongo`, `redis`) fail with `content digest … not found`: the Mac only has its own platform's layers, and kind imports `--all-platforms`. Fix: `docker save --platform linux/arm64 … -o x.tar` + `kind load image-archive x.tar`.
- Check what a node has with **`crictl inspecti <full name>`** (exit 1 if missing). **Not** `crictl images -q <name>`: for an unknown name it ignores the filter and lists everything.

### Kustomize
`k8s/shop/kustomization.yaml` lists all manifests and sets `namespace: shop`, so `kubectl apply -k k8s/shop` applies the whole shop and `kubectl diff -k k8s/shop` compares it. Built into kubectl; Helm comes in Phase 10.

### Drain, cordon, uncordon
- `kubectl cordon <node>`: no new pods scheduled there.
- `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data`: cordon + evict every pod. Deployment pods restart elsewhere; StatefulSet pods with local disks can't.
- `kubectl uncordon <node>`: schedulable again. **Kubernetes doesn't rebalance existing pods**: after the drain, all app pods stayed on `worker2` until a `rollout restart`.

## How Pagerless uses it
- New failure scenarios: **pod Pending (node affinity / no capacity)**, **drained node holding a database disk**, **ConfigMap changed but not rolled out**, **ImagePullBackOff** (we hit it for real), **database auth failures**.
- `kubectl get events`, pod `status.phase`, `restartCount`, endpoint readiness: the agent's evidence.
- `scripts/k8s-up.sh`: a reproducible environment from nothing in about 64 s, for SRE-Bench.

## Common mistakes
- **Secrets in git** (or in a ConfigMap).
- **Assuming a ConfigMap change applies itself** to env-var consumers.
- **Local disks for databases you expect to move.**
- **Running containers as root with a writable filesystem.**
- **Checks that can't say "no"** (our `crictl images -q` bug). Always test the negative case.
- **Forgetting kind can't see the Mac's images**, or loading only some nodes.

## Interview questions
1. When do you use a StatefulSet instead of a Deployment?
2. What happens to a StatefulSet pod with a local PersistentVolume when its node is drained?
3. Are Kubernetes Secrets secure? How would you improve them?
4. You changed a ConfigMap and nothing happened. Why, and what do you do?
5. How do you start things in order on Kubernetes, without `depends_on`?
6. What does `readOnlyRootFilesystem: true` protect against, and what must you add for apps that need scratch space?

<details><summary>Answers</summary>

1. When pods need a **stable identity** (fixed names/DNS) and **their own persistent storage** that follows that identity: databases, queues, clustered systems.
2. It's evicted, and its replacement can only be scheduled on the node where the volume lives (node affinity). With that node cordoned, it stays **Pending**, so the service is down until the node is uncordoned or the data is moved or restored.
3. By default they're only **base64-encoded** in etcd, readable by anyone with `get secrets` access. Improve with: RBAC least privilege, **encryption at rest** for etcd, short-lived credentials, and external secret managers (Vault, AWS/GCP secret managers, External Secrets Operator). And never commit them to git.
4. Pods read environment variables only at startup. Apply the ConfigMap, then `kubectl rollout restart` the Deployments that use it (or mount it as a file and have the app reload it, or include a hash of the config in the pod template so changes trigger a rollout).
5. You don't enforce order; you make components **tolerate** missing dependencies. Jobs retry (`backoffLimit`), apps report not-ready until dependencies work (readiness probes), and init containers can block a pod until a condition holds.
6. An attacker (or a bug) modifying binaries or config inside the container, or dropping malicious files. Mount an **emptyDir** (e.g. at `/tmp`) for legitimate scratch files.
</details>
