# 009 — fake shoppers (load generator), and the end of Phase 1

**Date:** 2026-11-17 · **Roadmap step:** 1.6 · **Branch:** `step/1.6-loadgen` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phase 0: tools, Docker, Kubernetes
✅ Phase 1: ShopVerse: catalog, cart, gateway, Compose, Kubernetes, and now fake shoppers   ← this entry
   🎯 Milestone M1 reached: the shop runs on Kubernetes, with traffic
👉 Next, Phase 2: observability (metrics, logs, traces in Grafana)
```

## 🎯 Goal
Give the shop a **heartbeat**: fake shoppers with realistic behaviour and a **daily rhythm**, running all the time inside the cluster. Use the same tool to **measure capacity** and to see what failures cost real users.

## 🧠 Concepts learned
- **Load testing:** Locust users, weighted tasks, think time, load shapes; RPS, p50/p95/p99; Little's law; saturation; CPU throttling as a bottleneck signal → [concepts/11-load-testing.md](../concepts/11-load-testing.md)
- **Stress tests through a rate limiter measure the rate limiter**
- **Redundancy only protects while one copy survives**
- **Verify after a rollout with a delay:** old pods serve during their preStop

## 🛠 What we built
| File | What it does |
|---|---|
| `services/loadgen/locustfile.py` | `Shopper` (own `X-User-Id`; browse 4, search 3, categories 1, product 4, add 2, view cart 2, change qty 1, empty cart 1; 409/404 = normal, 429 = failure); `TrafficShape` (24-hour curve fast-forwarded into `DAY_SECONDS`, 4 → 40 users, or constant; honours `--run-time`); a one-line `summary` log every 30 s |
| `services/loadgen/pyproject.toml`, `uv.lock` | locust 2.47.0 (gevent 26.9.0) |
| `services/loadgen/Dockerfile`, `.dockerignore` | `pagerless/loadgen:0.1` (281 MB), runs `locust --autostart` (test starts at once, web UI kept on 8089) |
| `k8s/loadgen/loadgen.yaml`, `kustomization.yaml` | Namespace `loadgen` + Deployment (1 replica, hardened) targeting `http://gateway.shop.svc.cluster.local` |
| `scripts/k8s-up.sh` | Now also builds/loads `pagerless/loadgen:0.1` and applies `k8s/loadgen` |

## ⌨️ Every command, what it did, what it showed

### Build and smoke test
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/1.6-loadgen` + `uv init --bare --name loadgen` + `uv add locust` | Project | locust 2.47.0 |
| 2 | `LOAD_SHAPE=constant USERS=10 timeout 90 uv run locust … --run-time 40s` | Smoke test, attempt 1 | **exit 127**: `timeout` doesn't exist on macOS |
| 3 | Same without `timeout` | Attempt 2 | Still running after 3 min. Log: `--run-time, --users or --spawn-rate have no impact on LoadShapes unless the shape class explicitly reads them`. Meanwhile healthy: 10 users ≈ 5 rps, p50 12 ms, p95 17 ms, 0 failures |
| 4 | `TaskStop` + `pkill -f "locust -H …"` | Stopped it | |
| 5 | Made `TrafficShape.tick()` return `None` after `parsed_options.run_time`; reran | Attempt 3 | **exit 0 after 41 s**: 215 requests, 0 failures, 5.4 rps, p50 12 / p95 24 / p99 42 ms; the action mix matched the weights |
| 6 | `kubectl -n shop logs -l app=gateway --since=60s \| grep -c rid=` | Did the gateway see it? | "6", suspiciously low |
| 7 | Same with `--tail=-1`; per pod | | **470** (`-l` defaults to the last 10 lines per pod); split **281 / 188** across the two gateway pods |

### Capacity
| # | Command | What it did | Result |
|---|---|---|---|
| 8 | Added `WAIT_MIN/WAIT_MAX`; stress 5/10/20/40 no-pause users × 25 s | 💥 Find the breaking point | **82–98% failures at ~2,800 rps**, p50 1–7 ms: all `429`. The test measured the **rate limiter**. Gateway CPU-throttle counter 10 → ~1,000; **catalog's unchanged** (backend fully protected) |
| 9 | `kubectl patch configmap shop-config` (limit 1,000,000) + `rollout restart deploy/gateway` | Temporarily lift the limit | `x-ratelimit-limit: 1000000` |
| 10 | Stress 2/5/10/20/40 users again | Real capacity | 675 → 965 → **1,159** → 1,097 → 998 rps; p50 3 → 4 → 6 → 11 → **40 ms**; **0 failures**. Throttle: **gateway 8,9 → 746,1019**; cart and catalog **unchanged** → **gateway CPU (500m) is the bottleneck**. Slowest at 40 users: cart writes (p95 ~81–83 ms) |
| 11 | `kubectl apply -k k8s/shop` + `rollout restart deploy/gateway` | Restore the limit | First check still said **1,000,000**: the request reached an old pod during its preStop wait |
| 12 | Six checks a moment later + `printenv` in each pod | | **20** everywhere; `kubectl diff -k` = no drift |

### In the cluster: a whole day
| # | Command | What it did | Result |
|---|---|---|---|
| 13 | `docker build -t pagerless/loadgen:0.1` + `kind load …` + `crictl inspecti` on both workers | Image | 12 s, 281 MB, present on both ✅ |
| 14 | `kubectl apply -k k8s/loadgen` | Started the shoppers (10:47:49 UTC) | `Shape test updating to 7 users` |
| — | (attempted `sleep 40; …`) | | Blocked by the harness; used `until …; do sleep 2; done` instead |
| 15 | Waited for 21 `summary` lines (one simulated day = 10 min) | Watched a fast-forwarded day | See the table below: **6,308 requests, 0 failures** |

| sim hour | users | rps | p50 | p95 |
|---|---|---|---|---|
| 01–05 (night) | 5–7 | 2.2–2.9 | 11–12 ms | 16–18 ms |
| 07 → 10 (morning) | 16 → 28 | 7.6 → 13.4 | 10 ms | 16 ms |
| **12 (lunch)** | **35** | 16.5 | 11 ms | 17 ms |
| 14–16 (afternoon dip) | 27 | 12.5–13.1 | 10 ms | 15 ms |
| **19 (evening peak)** | **40** | **18.7** | 10 ms | 15 ms |
| 22–24 (late) | 13 → 7 | 7.9 → 4.0 | 11–12 ms | 17 ms |

### Breaking it under load (40 constant shoppers, ~19 rps, measured with Locust's `/stats/requests` via `kubectl port-forward`)
| # | Command | What it did | Requests | Failed |
|---|---|---|---|---|
| 16 | `kubectl -n loadgen set env deploy/loadgen LOAD_SHAPE=constant USERS=40` | Peak load for testing | | |
| 17 | (nothing) | Baseline, 15 s | 300 | **0** |
| 18 | `kubectl delete pod <catalog>` | 💥 Graceful removal | 219 | **0** |
| 19 | `kubectl delete pod <catalog> --grace-period=0 --force` | 💥 Crash one catalog | 214 | **0** |
| 20 | Same for one cart pod | 💥 Crash one cart | 214 | **0** |
| 21 | `kubectl rollout restart` catalog + cart + gateway | 💥 Restart everything | 332 | **0** |
| 22 | `kubectl delete pod -l app=gateway --grace-period=0 --force` | 💥 Crash **both** gateways | 199 | **6 (3.02%)**: all `HTTP 0` (no response; connection failed) |
| 23 | `set env … USERS-` + `kubectl apply -k k8s/loadgen` | Back to the day curve | diff: no drift |

### One-command environment
| # | Command | What it did | Result |
|---|---|---|---|
| 24 | Added loadgen to `scripts/k8s-up.sh`; ran it on the live cluster | Idempotency | 11 s, everything "already"/"unchanged" |
| 25 | `kind delete cluster` + `./scripts/k8s-up.sh` | From nothing | **exit 0 in 66 s**: 6 images loaded, shop + shoppers running; first summary `users=6 rps=3.0 fail_pct=0.00 p50_ms=12` |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| The daily curve produced night, lunch and evening patterns | Realistic "normal" for the Phase 6 ML to learn (a peak is not an incident) |
| Latency flat all day (p95 ~15–18 ms) | Peak load (~19 rps) is ~2% of capacity |
| Capacity ~1,150 rps; then latency grows with no errors | **Saturation looks like slowness, not failure.** Percentiles catch it |
| Gateway throttled, backends not | The bottleneck is the gateway's CPU limit |
| Losing one copy of any service: 0 failures | Two replicas + readiness + preStop work |
| Losing both gateways: 3% of requests failed with no response | Redundancy fails when every copy goes at once (later: PodDisruptionBudgets, spreading) |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `exit 127` | `timeout` isn't on macOS | Use the tool's own time limit |
| Locust ran forever | `--run-time` ignored with a shape class | The shape reads `run_time` and returns `None` |
| Stress test: 98% failures | Rate limiter (429s) | Lift it temporarily, then restore from the file |
| `kubectl logs -l` showed 6 lines | `-l` implies `--tail=10` per pod | `--tail=-1` |
| Restored config looked unapplied | Checked during old pods' preStop window | Wait a few seconds before verifying |
| `sleep 40; …` blocked | Harness rule against long sleeps | `until <condition>; do sleep 2; done` |
| `${PIPESTATUS[0]}` printed nothing | zsh uses lowercase `pipestatus` | Capture `$?` directly, not through a pipe |

## 🤔 Decisions made
- Locust, in-cluster, fast-forwarded daily curve (10 min/day, 4 → 40 users), summary logs → [ADR-0011](../decisions/0011-load-generator.md)
- Realistic think time 1–3 s; stress mode via `WAIT_MIN/WAIT_MAX=0`
- 409 "out of stock" and 404 "already removed" are normal; 429 counts as a failure
- `scripts/k8s-up.sh` brings up shop **and** shoppers

## ✅ Check your understanding
1. Why did the first stress test show 98% failures, and why was that still good news?
2. At 40 no-pause users, throughput was *lower* than at 10, but latency was much higher. Why?
3. How do we know the gateway, and not catalog, is the bottleneck?
4. Crashing one catalog pod failed 0 requests, but crashing both gateway pods failed 6. What's the lesson?

<details><summary>Answers</summary>

1. No-pause users blew through their own rate limits, so the gateway answered 429 almost instantly, and the test measured the rate limiter. Good news: the backend was completely protected (catalog's CPU wasn't throttled at all).
2. The system was **saturated**: the gateway's CPU limit capped the work it could do, so extra concurrent requests just queued. By Little's law, roughly constant throughput with 4× the users means about 4× the time per request (p50 6 → 40 ms).
3. Its CPU-throttle counter (`nr_throttled` in the container's `cpu.stat`) jumped from ~10 to ~750–1,000 during the stress test, while cart's and catalog's didn't change.
4. Redundancy works while **at least one** copy survives: the Service sends traffic to the other pod. When every copy of a component goes at once, requests have nowhere to go. Protect against that by spreading replicas, PodDisruptionBudgets, and more replicas for critical components.
</details>

## 💼 Interview talking points
- "I built an always-on Locust load generator with weighted user journeys and a fast-forwarded 24-hour traffic curve, so the system has a realistic baseline for anomaly detection."
- "I found the shop saturates at about 1,150 rps; past that, p50 latency rose from 6 to 40 ms with zero errors, and CPU-throttle counters identified the gateway's CPU limit as the bottleneck."
- "My first stress test only measured the rate limiter (98% 429s). Recognising that, and that it proved the backend was protected, was more useful than the raw numbers."
- "Under steady load, killing any single pod, or restarting every deployment, cost zero failed requests; killing both gateway replicas cost 3%."

## ❓ Open questions / revisit later
- Gateway CPU is the bottleneck: try 3 replicas or 1 CPU, and re-measure (Phase 2 dashboards will make this easy).
- PodDisruptionBudgets + topology spread so a node drain or bad luck can't take both replicas of something.
- Still open from 008: why catalog's 503 (not 502) reached customers during the node drain.
- A real "checkout" once there's an orders service (Phase 5).

## ⏭ Next step
**Phase 2, 2.1 Metrics:** Prometheus + Grafana via Helm. Every service exposes RED metrics (rate, errors, duration), and we get dashboards for exactly the numbers we've been reading from Locust and logs by hand.
