# 008 — the shop on Kubernetes

**Date:** 2026-11-17 · **Roadmap step:** 1.5 · **Branch:** `step/1.5-kubernetes` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 1: build ShopVerse
   ✅ 1.1 catalog  ✅ 1.2 cart  ✅ 1.3 gateway  ✅ 1.4 Compose
   ✅ 1.5 the same shop on Kubernetes, with passwords   ← this entry
      1.6 fake shoppers (load generator)
```

## 🎯 Goal
Run all of ShopVerse on the kind cluster: databases as StatefulSets with their own disks and **passwords**, settings in a ConfigMap, passwords in Secrets, seeding as a Job, 2 copies of each app, locked-down containers, and the gateway reachable at `localhost:8007`. Then break it, and make the whole thing rebuildable with one script.

## 🧠 Concepts learned
- **StatefulSets, PersistentVolumeClaims, headless Services, ConfigMaps, Secrets, Jobs, NodePort, securityContext, Kustomize, drain/cordon/uncordon** → [concepts/10-kubernetes-for-a-real-app.md](../concepts/10-kubernetes-for-a-real-app.md)
- **Local disks pin a database to one node**
- **Pods read env vars only at start** (ConfigMap changes need a rollout restart)
- **"Retry until the world is ready"** instead of start-up ordering
- **Multi-platform images vs kind**
- **A check that can't say "no" is no check** (`crictl images -q`)

## 🛠 What we built / changed
| File | What it does |
|---|---|
| `k8s/kind-cluster.yaml` | Added `extraPortMappings`: Mac `127.0.0.1:8007` → node port 30080 |
| `k8s/shop/namespace.yaml`, `config.yaml` | Namespace `shop`; ConfigMap `shop-config` (URLs, timeouts, rate limits, cart TTL) |
| `k8s/shop/mongo.yaml` | Headless Service + StatefulSet `mongo` (auth on, 1 Gi PVC, probes, 768 Mi limit) |
| `k8s/shop/redis.yaml` | Headless Service + StatefulSet `redis` (`--requirepass`, AOF, 256 Mi PVC) |
| `k8s/shop/seed-job.yaml` | Job: `seed --if-empty`, retries up to 10× |
| `k8s/shop/catalog.yaml`, `cart.yaml`, `gateway.yaml` | Deployments (2 replicas, hardened, probes, limits, preStop) + Services; gateway is NodePort 30080 |
| `k8s/shop/kustomization.yaml` | `kubectl apply -k k8s/shop` applies everything into `shop` |
| `scripts/k8s-secrets.sh` | Creates `mongo-credentials` / `redis-credentials` with random passwords, only if missing |
| `scripts/k8s-up.sh` | Cluster → build → load images (verified) → secrets → apply → wait. Safe to rerun |

## ⌨️ Every command, what it did, what it showed

### Setup
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/1.5-kubernetes` + `docker compose down` | Branch; stopped the Compose shop to free RAM | 7 containers removed; volumes kept |
| 2 | `kubectl get storageclass` | What storage does kind give us? | `standard (default) rancher.io/local-path … WaitForFirstConsumer` |
| 3 | Edited `kind-cluster.yaml`, `kind delete cluster` + `kind create cluster --config …` | Recreated the cluster with the port mapping (step 0.3's playground `hello` went with it) | 22 s; `30080/tcp -> 127.0.0.1:8007` |
| 4 | `kind load docker-image <5 images> --nodes pagerless-worker,pagerless-worker2` | Copy images into the workers | Our 3 OK in 1–2 s; **`redis:8.0-alpine` and `mongo:8.0` FAILED** |
| 5 | `kind load docker-image redis:8.0-alpine …` (single, to see why) | | `ctr: content digest sha256:7b67… not found`: multi-platform image, only ARM layers on the Mac |
| 6 | (first attempt at #7 used `rm -f "$f"` on a variable) | | Blocked by a safety check (variable-built delete path); redone with literal paths |
| 7 | `docker save --platform linux/arm64 <img> -o x.tar` + `kind load image-archive x.tar --nodes …` | ARM-only export, then load | redis 24 MB in 1 s, mongo **299 MB** in 6 s; `crictl images` shows all 5 |
| 8 | `./scripts/k8s-secrets.sh` (twice) | Create passwords | `created` ×2, then `already exists (unchanged)` ×2 |
| 9 | Wrote all manifests; `kubectl apply -k k8s/shop --dry-run=server` | Validated against the cluster | 13 objects OK; warning about the namespace's missing `last-applied-configuration` (script used `kubectl create`) |
| 10 | Changed the script to `kubectl create ns … --dry-run=client -o yaml \| kubectl apply -f -` | Declarative namespace creation | Warning gone on later runs |

### Run it
| # | Command | What it did | Result |
|---|---|---|---|
| 11 | `kubectl apply -k k8s/shop` + rollout/wait for mongo, redis, seed, catalog, cart, gateway | Deployed the shop | **Ready in 22 s** |
| 12 | `kubectl -n shop get pods -o wide`, `get pvc`, `logs job/seed`, `get svc` | Looked around | 8 pods Running, **0 restarts**, each pair split across both workers; seed **restarts=2** then `inserted 5000 products`; PVCs Bound (1 Gi, 256 Mi); only gateway is NodePort |
| 13 | `docker stats` on the nodes | Memory | worker 399 MiB, worker2 296 MiB, control-plane 643 MiB ≈ **1.3 GB** |
| 14 | `curl localhost:8007/status`, search "keyboard", add 2, view cart | Shopping on Kubernetes | all ready; 2 items, 23,724.00 |
| 15 | `kubectl exec mongo-0 -- mongosh --eval '…countDocuments()'` (no password) | 🔒 Auth check | `Command aggregate requires authentication` |
| 16 | `kubectl exec redis-0 -- redis-cli GET anything` | 🔒 | `NOAUTH Authentication required.` |
| 17 | `mongosh -u … -p … --authenticationDatabase admin` | With the password | 5000 products |
| 18 | `kubectl get secret mongo-credentials -o jsonpath='{.data.password}' \| base64 -d \| wc -c` | What a Secret is | Keys `password`, `username`; decodes to a 48-char password (**value not printed**): base64 ≠ encryption |
| 19 | `kubectl exec <catalog> -- sh -c 'id -u; touch /app/hack; touch /etc/hack; touch /tmp/ok'` | 🔒 Hardening | uid 10001; `/app` and `/etc` → **Read-only file system**; `/tmp` allowed; caps `drop: ALL`; no privilege escalation |

### Breaking it
| # | Command | What it did | Result |
|---|---|---|---|
| 20 | `timeline.py` (5 req/s, per-second status codes) + `kubectl delete pod mongo-0` | 💥 Lose the database pod | ~**10 s** of `503 database unavailable` (each ~2.5 s, the DB timeout); `mongo-0` back with the **same name and disk**, 5,000 products, restarts 0. catalog endpoints stayed **ready** (3 failures × 5 s = 15 s before unready; Mongo was back in ~10 s) |
| 21 | `kubectl get pv … nodeAffinity` | Where's Mongo's disk? | Pinned to `pagerless-worker` (where mongo-0 runs) |
| 22 | `kubectl drain pagerless-worker --ignore-daemonsets --delete-emptydir-data` (+ timeline) | 💥 Node maintenance | catalog/cart/gateway pods evicted and **restarted on worker2** within seconds; **`mongo-0` Pending**: `0/3 nodes are available: 1 node(s) didn't match PersistentVolume's node affinity, 1 node(s) had untolerated taint(s), 1 node(s) were unschedulable` |
| 23 | `kubectl uncordon pagerless-worker` (t≈33 s) | 🔧 Node back | mongo-0 Ready on `pagerless-worker`. Customer saw **~40 s of 503** (t=3–41 s) |
| 24 | `kubectl get events` (catalog Unhealthy), gateway logs, endpointslices | Did catalog go unready? | **29 readiness failures**, yet customers got catalog's own **503** (not the gateway's 502 for an empty Service), and requests took ~2.5 s (reaching catalog). **Not explained yet** (open question) |
| 25 | Changed `RATE_LIMIT_CAPACITY` 20 → 5 in `config.yaml` + `kubectl apply -k` | 💥 Config change | ConfigMap says 5, gateway **still 20** after 5 s: env vars are read only at start |
| 26 | `kubectl -n shop rollout restart deployment/gateway` | 🔧 | Limit **5** |
| 27 | Reverted to 20, `apply`, `rollout restart` catalog/cart/gateway | 🔧 Revert + rebalance | Limit 20; pods **4 / 4** across workers again (after the drain all were on worker2); `kubectl diff -k` = no differences |

### The one-command rebuild
| # | Command | What it did | Result |
|---|---|---|---|
| 28 | `./scripts/k8s-up.sh` on the running cluster | Idempotency check | 9 s; all "already exists"/"unchanged"; StatefulSets report `configured` (a known quirk with `volumeClaimTemplates`) but **did not restart** (pod ages older than the run) |
| 29 | `kind delete cluster` + `./scripts/k8s-up.sh` | 💥 Rebuild from nothing | ❌ **exit 1 after 397 s**: 7 pods `ImagePullBackOff`. Step 3 claimed every image was "already on the nodes" |
| 30 | `crictl images -q pagerless/cart:0.1` and `… does/not-exist:1` on a fresh node | Why? | Both printed **10 lines**: for an unknown name crictl **ignores the filter and lists everything**, so the check always said "yes" |
| 31 | `crictl inspecti <name>` for missing and present images | A check that can say no | Missing → exit 1; present (`docker.io/kindest/kindnetd:…`) → exit 0; needs the **full** name |
| 32 | Fixed the script (`full_name` + `on_all_workers` via `crictl inspecti`, and verify after loading); rerun | 🔧 On the broken cluster | exit 0 in 32 s: all 5 loaded; the `ImagePullBackOff` pods **recovered on their own** |
| 33 | `kind delete cluster` + `./scripts/k8s-up.sh` | 🔧 Rebuild from nothing, again | ✅ **exit 0 in 64 s**: 5 images loaded + verified, new secrets, 5,000 products, 8 Running + seed Completed, 4 / 4 per node |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| Seed failed twice, then succeeded | No start-up ordering on Kubernetes; idempotent jobs retry until dependencies exist |
| mongo-0 came back as mongo-0 with its data | StatefulSet identity + PVC |
| Draining the DB's node → 40 s outage | **Local disks pin databases to a node.** A key Pagerless scenario: symptom in catalog, cause = drained node |
| Stateless pods moved instantly; nothing rebalanced afterwards | Deployments are portable; Kubernetes doesn't move running pods back |
| ConfigMap change had no effect until restart | Env vars are read at startup |
| Without a password: `requires authentication` / `NOAUTH` | The step 1.1 security gap is closed |
| `/app` read-only, uid 10001, no capabilities | Containers are locked down |
| The rebuild script passed on an existing cluster but failed from scratch | Only a clean-slate run proves a setup script; and a check must be tested on its "no" case |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `kind load docker-image mongo:8.0` → `ctr: content digest … not found` | Multi-platform image; the Mac only has its own platform's layers; kind imports all platforms | `docker save --platform linux/arm64 … -o x.tar` + `kind load image-archive x.tar` |
| Delete command blocked by a safety check | `rm -f "$f"` with a variable-built path | Literal paths (and `rm -f -- "$archive"` from `mktemp` inside the script) |
| `kubectl apply` warning: namespace missing `last-applied-configuration` | Namespace created imperatively (`kubectl create`) | `kubectl create ns … --dry-run=client -o yaml \| kubectl apply -f -` |
| `sed: unknown option to s` in a test | `/app` in the replacement text with `/` delimiters | Use `#` as the sed delimiter |
| `mongo-0` Pending during drain | local-path PV pinned to the drained node | `kubectl uncordon`; long-term: network storage or replicas |
| ConfigMap change not applied | Env vars read at start | `kubectl rollout restart deployment/<name>` |
| Fresh rebuild: 7 pods `ImagePullBackOff` | `crictl images -q` "already loaded" check always true | `crictl inspecti` with full names, on every worker, plus verification after loading |

## 🤔 Decisions made
- StatefulSets on local-path, Secrets from a script, ConfigMap, seed Job, NodePort → 8007, Kustomize, hardening → [ADR-0010](../decisions/0010-shop-on-kubernetes.md)
- 2 replicas per app; Mac port **8007** for the Kubernetes shop (8006 stays Compose's)

## ✅ Check your understanding
1. When `mongo-0` was deleted it came back with all its data, but when its node was drained it couldn't start at all. Why the difference?
2. You lowered the rate limit in the ConfigMap and nothing changed. What was missing, and why?
3. Why did the first from-scratch rebuild fail even though the script had worked fine minutes earlier?
4. If someone gets a shell inside a catalog pod, what stops them from changing the app's code?

<details><summary>Answers</summary>

1. Deleting the pod: the StatefulSet recreated `mongo-0` on the **same node**, where its local disk lives. Draining: that node was **cordoned**, and the disk can't move to another node (PV node affinity), so no node was both allowed and able to run it, and it stayed Pending.
2. A **restart of the pods**. Environment variables from a ConfigMap are copied into the container only when it starts; `kubectl rollout restart` replaces the pods so they pick up the new value.
3. On the old cluster the images really were present, so the faulty "already loaded?" check happened to give the right answer. On a fresh cluster the check (`crictl images -q`) still said "yes", because it lists everything for unknown names, so nothing was loaded. Only a clean-slate run exposed it.
4. `readOnlyRootFilesystem: true` (they can't modify `/app`), running as non-root uid 10001, `drop: ALL` capabilities, no privilege escalation, and seccomp. Only `/tmp` (an emptyDir) is writable.
</details>

## 💼 Interview talking points
- "I run MongoDB and Redis as StatefulSets with per-pod volumes and authentication from Kubernetes Secrets generated at deploy time, never committed."
- "I drained the node holding the database's local volume and measured a 40-second outage with the pod stuck Pending on volume node affinity. That's exactly the class of failure my AI SRE has to diagnose."
- "App containers run non-root with a read-only root filesystem, all capabilities dropped and seccomp on; I verified write attempts fail."
- "My environment script rebuilds the cluster and shop from nothing in about a minute. A clean-slate run caught a bug where an idempotency check could never return false; I replaced it with one I tested in both directions."

## ❓ Open questions / revisit later
- ✅ **Answered in journal 010:** callers' keep-alive connection pools keep using already-open connections to not-ready pods; readiness only steers *new* connections. Original question: **Why did customers get catalog's 503 instead of a 502** during the drain, although catalog's readiness probe failed 29 times? Investigate with metrics in Phase 2 (one possibility, unverified: traffic still reaching pods when no endpoint is ready).
- The StatefulSet `configured` message on every apply (a defaulted `volumeClaimTemplates` field?). Harmless, but noisy.
- Spread pods automatically after a drain (`topologySpreadConstraints` or the descheduler).
- Rate-limit and cart data are lost when the cluster is recreated (expected); add a backup/restore scenario later.
- Recreating the cluster deleted step 0.3's playground; re-apply `k8s/playground/hello.yaml` if needed.

## ⏭ Next step
**1.6 Load generator:** fake shoppers with realistic, day-shaped traffic, so there's always "real" activity to watch, measure, and break.
