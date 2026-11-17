# 013 — Chaos Mesh: breaking things on purpose

**Date:** 2026-11-17 · **Roadmap step:** 3.1 · **Branch:** `step/3.1-chaos-mesh` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phase 0–1: ShopVerse on Kubernetes, with shoppers
✅ Phase 2: we can SEE everything (metrics, logs, traces)
👉 Phase 3: break things on purpose
     ✅ 3.1 Chaos Mesh   ← this entry
        3.2 scenario runner (ground truth) · 3.3 bad deploys
```

## 🎯 Goal
Install **Chaos Mesh** fenced to the `shop` namespace, run pod-kill and latency experiments (plus a partition and CPU stress), and see each failure in metrics, logs and traces. Done when: *you see the failure in Grafana*.

## 🧠 Concepts learned
- **Chaos engineering, Chaos Mesh CRDs, blast radius, namespace fence, failure fingerprints** → [concepts/15-chaos-engineering.md](../concepts/15-chaos-engineering.md)
- **Network delay makes the *dependency* look slow** (MongoDB innocent, catalog's network guilty)
- **A killed pod is a new pod, not a restart**
- **Retry budgets must fit inside the caller's timeout** (found by chaos, fixed)
- **Cool-downs between experiments** (otherwise baselines are polluted)

## 🛠 What we built / changed
| File | What it does |
|---|---|
| `chaos/chaos-mesh-values.yaml` | Chaos Mesh 2.8.8: containerd runtime + socket, 1 controller, **enableFilterNamespace**, no dashboard |
| `k8s/shop/namespace.yaml` | Annotation `chaos-mesh.org/inject: enabled` (the only namespace chaos may touch) |
| `chaos/experiments/01-pod-kill-catalog.yaml` | PodChaos pod-kill, `mode: one`, catalog |
| `chaos/experiments/02-delay-catalog.yaml` | NetworkChaos delay 300 ms ± 50, all catalog pods, 2 min |
| `chaos/experiments/03-partition-cart-redis.yaml` | NetworkChaos partition cart ↔ redis, both directions, 60 s |
| `chaos/experiments/04-cpu-stress-gateway.yaml` | StressChaos 2 CPU workers at 100%, one gateway pod, 90 s |
| `chaos/experiments/99-fence-test-grafana.yaml` | Must-fail safety test against Grafana |
| `chaos/observe.py` | PEAK vs baseline of key Prometheus signals for a time window |
| `services/cart/app/store.py` | Redis timeouts 0.5 s, 2 retries (worst case ≈ 1.7 s < gateway's 3 s) |
| `services/cart/tests/test_cart.py` | `test_redis_worst_case_wait_fits_inside_the_gateways_budget` |
| `scripts/k8s-up.sh` | Step 5 now "platform" + Chaos Mesh (pinned) |
| `compose.yaml`, `k8s/shop/cart.yaml` | cart **0.7** |

## ⌨️ Every command, what it did, what it showed

### Install
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/3.1-chaos-mesh`; `helm repo add chaos-mesh …`; `helm search repo` | Branch; chart | chaos-mesh **2.8.8** |
| 2 | `kubectl get nodes -o jsonpath=…containerRuntimeVersion`; `ls /run/containerd/containerd.sock` | What runs containers on the nodes? | **containerd 2.3.4**; the socket exists. Chart defaults: `runtime: docker`, `socketPath: /var/run/docker.sock`, `enableFilterNamespace: false`, `controllerManager.replicaCount: 3` |
| 3 | `kubectl apply -k k8s/shop` (namespace annotation) | Open the fence for `shop` only | `chaos-mesh.org/inject: enabled` |
| 4 | `helm upgrade --install chaos-mesh … -n chaos -f chaos/chaos-mesh-values.yaml --wait` | Install | deployed in **130 s**: controller-manager, chaos-daemon on **both** workers, dns-server; **25 chaos CRDs** (podchaos, networkchaos, stresschaos, iochaos, timechaos, dnschaos, httpchaos, …) |
| 5 | `kubectl -n loadgen set env deploy/loadgen LOAD_SHAPE=constant USERS=30` | Steady traffic for fair comparisons | ~14.5 req/s at the gateway |

### Experiments (`chaos/observe.py <start> <end>` after each)
| # | Experiment | Result |
|---|---|---|
| 6 | 💥 `01-pod-kill-catalog` | Killed `catalog-…-p77t4` → replaced by `…-5njg5`. **No 5xx**, p95 flat (gateway 22 → 21 ms). New pod CPU-throttled **12.5%** at startup. Restarts **2 → 2**: a killed pod is a new pod, not a restart |
| 7 | 💥 `02-delay-catalog` (+300 ms, 2 min) | `AllInjected=True`; removed automatically after **123 s**. From inside a catalog pod, a call to cart took **1,038 ms** (normally ~2). p95: catalog 7.6 → **959 ms**, cart 9.7 → **952**, gateway 21.6 → **1,968**; errors ~0 (502 0.05/s) |
| 8 | TraceQL `{resource.service.name="cart" && kind=server && duration > 600ms}` → `trace_tree.py` | A slow add-to-cart: 9 spans, **650 ms**; cart → catalog CLIENT **643 ms**, catalog SERVER only **297 ms**, of which MongoDB `find` **296 ms**. MongoDB *looks* slow but isn't (catalog's outgoing query packets were delayed); the extra ~345 ms is catalog's delayed *replies*, invisible inside catalog's own span |
| — | (first attempt at #9 began with `sleep 30`) | Blocked by the harness: rewritten with until-loops on real conditions, run in the background |
| 9 | 💥 `03-partition-cart-redis` (60 s), cart **0.6** | Both cart pods NotReady after **19 s**; gateway → redis still reachable ("yes"); Ready again 4 s after. Peaks: gateway **502 1.23/s + 504 1.27/s**; **cart p95 9,948 ms**; `dependency_errors{redis, TimeoutError}` 0.58/s; **no fail_open**. Logs: 58 × `redis error` / `TimeoutError: Timeout connecting to server` (vs DNS errors when Redis was scaled to 0). Baseline polluted by #7 |
| — | Diagnosis | **Bug:** cart's Redis budget (2 s × 4 attempts + backoff ≈ 8–10 s) > the gateway's 3 s for cart, so the gateway answered "cart timed out", hiding Redis. Breaks the timeout-layering rule from journal 006 |
| 10 | 💥 `04-cpu-stress-gateway` (90 s) | Stressed `gateway-…-npk5f`: **CPU throttled 99.6%**; its twin **0%**; gateway p95 → **79.5 ms** (~4×); no new errors (baseline polluted by #9) |
| 11 | 🔒 `99-fence-test-grafana` | `Selected=False AllInjected=False`; event **"Failed to select targets: no pod is selected"**; Grafana: same pod, same start time ✅ |
| 12 | cart fix: timeouts 0.5 s, 2 retries; budget test; `uv run pytest -q` | 🔧 | **26 passed** |
| 13 | cart **0.7** + Chaos Mesh in `k8s-up.sh`; `./scripts/k8s-up.sh` | Roll out | exit 0 in 134 s; `cart:0.7: loaded`; step "5/7 platform …" installs chaos-mesh |
| 14 | 2-minute quiet wait, then 💥 `03-partition-cart-redis` again (cart **0.7**) | Re-test with a clean baseline | **503 2.61/s** (cart's own "cart storage unavailable") instead of 504; 504 **0.04/s**; 502 0.24/s; **cart p95 2,436 ms** (< 3 s; histogram-bucket interpolation between 1 and 2.5 s); Redis `TimeoutError` 2.83/s |
| 15 | `kubectl -n loadgen set env … USERS-` + `kubectl apply -k k8s/loadgen`; check leftovers + drift | Restore | shoppers back on the day curve; **0 leftover experiments**; no drift |
| 16 | Memory | | nodes 1.39 + 1.18 + 1.29 GiB ≈ **3.9 GB** |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| Pod-kill: 0 errors, a new pod, restart count unchanged | Redundancy works. Detection must look at pod replacement and events, not only restarts |
| Delay: latency up everywhere, errors ~0 | "Slow, not broken": error-rate alerts miss it; latency SLIs catch it |
| Delay: MongoDB span slow while MongoDB is healthy | The deepest slow span isn't always the root cause; reason about where the delay is injected (both sides of a call) |
| Partition: `TimeoutError` + no fail_open; Redis-down earlier: DNS error + fail_open | Two failures with different fingerprints: the agent can tell "link cut" from "Redis down" |
| CPU stress: one pod 99.6% throttled, its twin 0% | Saturation is per pod; aggregate CPU hides it |
| Fence test: nothing selected | Chaos can't reach monitoring |
| Before/after the fix: 504 "cart timed out" → 503 from cart | **Chaos found a design bug**, and a re-test proved the fix |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| (avoided) Experiments would inject nothing | Chart defaults to the Docker runtime; kind uses containerd | `chaosDaemon.runtime: containerd` + socket path |
| Command starting with `sleep 30` blocked | Harness rule | Until-loops on real conditions; run in the background |
| Gateway 504 "cart timed out" during a Redis partition; cart p95 ~10 s | cart's Redis retry budget > the gateway's timeout | 0.5 s timeouts, 2 retries; budget test; cart 0.7 |
| Baselines polluted by the previous experiment | No cool-down | 2-minute quiet period before re-testing; the scenario runner (3.2) will enforce it |
| Shoppers reset to the day curve by `k8s-up.sh` mid-experiment | The script re-applies `k8s/loadgen` | Set constant load again after rollouts |

## 🤔 Decisions made
- Chaos Mesh 2.8.8, containerd, namespace fence on `shop` only, experiments as YAML in git, `observe.py` fingerprints → [ADR-0015](../decisions/0015-chaos-mesh.md)
- Retry budgets must fit inside the caller's timeout (cart 0.7)

## ✅ Check your understanding
1. Why didn't killing a catalog pod change the restart count?
2. During the delay experiment, MongoDB's span was 296 ms. Was MongoDB slow?
3. How can you tell "cart can't reach Redis" from "Redis is down" using only metrics?
4. Why did the gateway answer 504 before the fix and 503 after?

<details><summary>Answers</summary>

1. Pod-kill deletes the whole pod; the ReplicaSet creates a new pod with a new name and restart count 0. The restart counter only counts container restarts inside the same pod.
2. No. Chaos Mesh delayed packets *leaving catalog*, including its queries to MongoDB, so the client span measured the delay. MongoDB itself answered at normal speed.
3. Link cut: cart's `dependency_errors{redis, TimeoutError}` rises but the gateway's rate limiter stays `allowed` (the gateway still reaches Redis). Redis down: both cart and the gateway fail (`fail_open` rises), and the errors are connection/DNS failures.
4. Before: cart spent up to ~10 s retrying Redis, longer than the gateway's 3 s wait, so the gateway timed out first (504, "cart timed out"). After: cart gives up within ~1.7 s and answers its own 503 "cart storage unavailable", which names the real problem.
</details>

## 💼 Interview talking points
- "I run chaos experiments as Kubernetes CRDs with Chaos Mesh, fenced to one namespace by annotation. I verified the fence by attacking Grafana and confirming nothing was selected."
- "A 300 ms network delay on catalog made its MongoDB spans look slow even though MongoDB was healthy. A good example of why the deepest slow span isn't automatically the root cause."
- "Chaos found a real bug: my Redis retry budget was longer than the upstream gateway's timeout, so partitions surfaced as misleading 504s. I tightened the budget, added a test that enforces it, and re-ran the experiment: 504s turned into accurate 503s and p95 dropped from 10 s to 2.4 s."
- "Each failure type has a distinct fingerprint across metrics, logs and traces. That's the labelled data my AI SRE will be evaluated on."

## ❓ Open questions / revisit later
- Show experiments as Grafana **annotations** (e.g. collect the `chaos` namespace's events/logs, or have the scenario runner write them).
- The gateway still uses 3 s for both connect and read; a shorter connect timeout would turn "nothing to connect to" into fast 502s.
- Memory-pressure (OOMKilled) experiments come with bad deploys in 3.3.
- chaos-daemon is privileged on every node; fine locally.

## ⏭ Next step
**3.2 Scenario runner:** a script that picks a failure, injects it at a random moment, records the **ground truth** (what, where, when) in MongoDB, waits, cleans up, and enforces a cool-down. These records become the answer key for grading Pagerless.
