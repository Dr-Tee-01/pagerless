# 015 — Bad deploys: when the release itself is the bug

**Date:** 2026-11-17 · **Roadmap step:** 3.3 · **Branch:** `step/3.3-bad-deploys` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 3: break things on purpose
   ✅ 3.1 Chaos Mesh: inject failures by hand
   ✅ 3.2 scenario runner: inject + record the answer key
   ✅ 3.3 bad deploys: broken RELEASES, rolled out and rolled back   ← this entry (Phase 3 complete)
Phase 4: the first AI agent (diagnose only)                          ← next
```
**Analogy:** so far we've broken the *kitchen* (power cuts, slow deliveries). Now the *recipe* is wrong: a new version of the soup goes out and customers get sick. The fix isn't to repair the kitchen; it's to go back to the old recipe card.

## 🎯 Goal
Three broken releases of catalog, each a classic real-world bad deploy, rolled out with `kubectl set image` and fixed with `kubectl rollout undo`; then the scenario runner learns to do the same with an answer key. Done when: `rollout undo` fixes each one by hand.

## 🧠 Concepts learned
- **Revisions are ReplicaSets; rollback = copy an old template forward; rolling-update maths (maxSurge 1 / maxUnavailable 0 with 2 replicas); stuck rollouts; change-cause; OOMKilled; StatefulSet forced rollback** → [concepts/17-rollouts-and-rollbacks.md](../concepts/17-rollouts-and-rollbacks.md)
- **Health checks only catch the bugs they test:** two of three bad releases rolled out "successfully"
- **Logs leak answers:** Python tracebacks print file names, function names and the failing line *with its comment*
- **Keep-alive stickiness shapes a leak:** one pod took most traffic and leaked fast; its twin stayed flat until it died

## 🛠 What we built
| File | What it does |
|---|---|
| `services/catalog/app/pricing.py` | Three bad-release hooks, active only when the image was built with `BUILD_VARIANT`: `load_rules()` (crash-on-start: missing `CATALOG_PRICING_SERVICE_URL`), `apply_rules()` (error-spike: 30% `RuntimeError`), `remember_recent_requests` middleware (memory-leak: 512 KB per request, never trimmed). Neutral names; explanation only in the docstring |
| `services/catalog/app/main.py` | Calls the hooks (startup, middleware, both product reads) |
| `services/catalog/Dockerfile` | `ARG BUILD_VARIANT=""` → `ENV BUILD_VARIANT` in the runtime stage |
| `services/catalog/tests/test_pricing.py` | 6 tests: normal build has no bugs; ~30% failures; leak per request (not probes); crash without the setting; **tracebacks contain no giveaway words** (×2) |
| `scripts/k8s-up.sh` | Builds + loads `BAD_RELEASES="0.9.1:memory-leak 0.9.2:error-spike 0.9.3:crash-on-start"` |
| `compose.yaml`, `k8s/shop/{catalog,seed-job}.yaml` | catalog `0.9` |
| `k8s/observability/tempo-values.yaml` | Tempo blocks every 5 min / 50 MB, memory limit 1 Gi (the OOM incident below) |
| `chaos/runner/runner/scenarios.py` | `BadDeploy` scenario type + 3 scenarios (`fault_type: bad_deploy`); `CHAOS` / `DEPLOYS` views |
| `chaos/runner/runner/k8s.py` | `deployment_state`, `release` (set image, then change-cause), `new_replicaset`, `rollback`, `nodes_missing_image` |
| `chaos/runner/runner/run.py` | v0.2: `ChaosFault` / `DeployFault` share one lifecycle; deploys gate on "good image fully rolled out", record the previous revision, roll back to it in `finally` |
| `chaos/runner/runner/prom.py` | Impact adds container restarts, OOMKilled pods, peak memory per pod |
| `chaos/runner/runner/__main__.py` | `validate` dry-runs `set image` + checks images on every worker; `cleanup` rolls back a Deployment left on a bad release |
| `chaos/runner/tests/test_scenarios.py` | 22 tests (6 new): bad-deploy well-formed, tags match k8s-up's build list, release order, baseline refusal |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/3.3-bad-deploys` | Step branch | ✅ |
| 2 | (write `faults.py`, hooks, Dockerfile arg, tests) `uv run pytest -q` in `services/catalog` | Tests | 24 passed |
| 3 | `docker build --build-arg BUILD_VARIANT=… -t pagerless/catalog:0.8.x`, `docker inspect` | First bad images | `BUILD_VARIANT` set correctly in each |
| 4 | `./scripts/k8s-up.sh` | Roll everything | 💥 **failed at step 5**: `UPGRADE FAILED: resource StatefulSet/observability/tempo not ready… 1 pods have failed` |
| 5 | `kubectl -n observability get pod tempo-0`; `describe`; `logs --previous` | Why? | `CrashLoopBackOff`, 10 restarts, last state **OOMKilled exit 137**, limit 512 Mi; log ends `completing block` |
| 6 | `helm show values grafana/tempo --version 1.24.4`; `helm show chart … \| grep deprecated` | What can we tune? | `tempo.ingester` options exist; chart has `deprecated: true` (explains the "this chart is deprecated" warning) |
| 7 | `docker exec pagerless-worker2 du -sh …/wal/*` | Size of the stuck block | `e1af4d39…` = **23 MB** (compressed) |
| 8 | PromQL `max_over_time(container_memory_working_set_bytes{pod="tempo-0"}[3h])` | Memory history | ~300 Mi normally, **509 Mi** peak vs 512 Mi limit |
| 9 | Edit `tempo-values.yaml`; `helm template … \| grep` | Smaller blocks + 1 Gi; check render | `max_block_duration: 5m`, `max_block_bytes: 50000000`, `limits.memory: 1Gi` rendered |
| 10 | `./scripts/k8s-up.sh` (background) | Retry | 💥 same failure (and the notice said "exit 0": it was `echo`'s exit code) |
| 11 | `kubectl get sts tempo -o jsonpath='{.status.currentRevision} {.status.updateRevision}'` + pod's hash/limit | Did the fix apply? | StatefulSet `68f5…` (1 Gi), pod still `697d…` (512 Mi): **the update never replaced the crash-looping pod** |
| 12 | `kubectl -n observability delete pod tempo-0` | **Forced rollback** | New pod has 1 Gi… and is **OOMKilled again** completing the same block |
| 13 | `scale sts/tempo --replicas=0`; `docker exec … mv …/e1af4d39… /var/tempo-quarantine/`; `scale --replicas=1`; `rollout status` | Quarantine (not delete) the poisoned block | tempo-0 **Running, 0 restarts** |
| 14 | `./scripts/k8s-up.sh` | Finish the shop + shoppers | exit 0; catalog 0.8 live |
| 15 | `annotate deploy/catalog kubernetes.io/change-cause="release 0.8"`; `rollout history` | Label the good release | rev 2 "release 0.8" |
| 16 | `python -m runner validate` | All scenarios incl. new ones | 10/10 OK, bad images on all workers |
| 17 | 💥 `set image … catalog:0.8.3` + annotate; `rollout status --timeout=60s` | **Crash-on-start** by hand | `timed out` (exit 1); 1 new pod `CrashLoopBackOff`, both old pods Running |
| 18 | `logs <new pod> --previous`; gateway 5xx over 2 min | Why / who noticed? | `KeyError: 'CATALOG_PRICING_SERVICE_URL'`; **0 errors of 464** requests |
| 19 | Read the full traceback | 🔍 | **Leak:** `/app/app/faults.py` and the comment `bad-release scenarios only (step 3.3)` printed in the traceback |
| 20 | `kubectl rollout undo deploy/catalog`; `rollout status`; `history`; `get rs` | 🔧 Rollback | done **within the same second** (old pods never left); revision 2 → **4**; kubectl warned about `last-applied-configuration` |
| 21 | Rename → `pricing.py` (neutral names/comments), new traceback test; `uv run pytest -q` | 🔧 Fix the leak | catalog **26 passed** |
| 22 | Versions → good **0.9**, bad **0.9.1/0.9.2/0.9.3** (immutable tags); runner tests | Bump | 22 passed |
| 23 | `./scripts/k8s-up.sh`; annotate "release 0.9"; `validate` | Build, load, roll out | exit 0; rev 5 "release 0.9"; 3 bad images on all workers; Tempo up 10 min, 0 restarts |
| 24 | 💥 `set image … catalog:0.9.2`; `rollout status` | **Error-spike** by hand | "**successfully rolled out**" in 9 s, exit 0 |
| 25 | PromQL by status (1 min), after 75 s | Customer impact | catalog **256 × 500 of 862 (29.7%)**; gateway **231 × 500**, **41 × 503** (cart → "catalog unavailable"), 4 × 502 (old pod draining); **both pods Ready, 0 restarts** |
| 26 | LogQL `sum by (msg) (count_over_time({app="catalog",level="ERROR"} \| json [2m]))`; raw line from Loki | What the agent would see | 363 × "Exception in ASGI application"; traceback ends `pricing.py … apply_rules … RuntimeError: pricing rule not found for product` (clean). **No `request_id`/`trace_id` on those lines**; access-log `msg` embeds the product id |
| 27 | `rollout undo`; 500s in last 30 s | 🔧 Rollback | **12 s**; catalog 500s → **0** |
| 28 | 💥 `set image … catalog:0.9.1`; sample memory every 15 s (`watch_leak.py`) | **Memory-leak** by hand | pod `nfdl9` 57 → 179 Mi in 2 min, **OOMKilled exit 137** at ~13:55:00, restarted at 9 Mi; pod `gnrz4` flat at 55–68 Mi **until nfdl9 died**, then 68 → 191 Mi in 45 s |
| 29 | Restart reason + gateway 5xx (4 min) | Cost | `OOMKilled exit=137`; **12 errors of 976** (7 × 504, 4 × 503) |
| 30 | `rollout undo` | 🔧 Rollback | 12 s; pods from ReplicaSet `cfb48cbf4` again (**same template = same ReplicaSet**) |
| 31 | `runner run bad-deploy-catalog-errors`, then `run bad-deploy-catalog-crash --cooldown 60` | Automated, with answer key | errors: gate waited for the leak rollback, injected 13:56:55 (RS `9d495df66`), rolled back 13:59:08, **recovered 20 s later**, **414 of 2,207 failed**. crash: injected 14:01:54 (RS `79c8f9bf8c`), **0 of 406 failed**, ~4 restarts of the new pod, recovered 10 s after rollback |
| 32 | `runner history --n 2`; read one record; `runner cleanup`; image + history | Answer key + state | `fault_type: bad_deploy`, `previous_revision: 9`, target ReplicaSet recorded; 0 leftovers; catalog on 0.9 |
| 33 | PromQL `query_range` Tempo memory (3 min steps, 26 min) | Is the Tempo fix holding? | 0 restarts in 27 min, 5 blocks completed; sawtooth **118 → 514 → 348 Mi** (brief peak 585): bounded, but above the old 512 Mi limit |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| Crash-on-start: rollout stuck, **0 customer errors** | maxUnavailable 0 + readiness = the built-in safety net. The incident is "a deploy is stuck", not "customers are hurting" |
| Error-spike: "successfully rolled out", both pods Ready, **19–30% errors** | The worst kind: every pipeline check passes. Only RED metrics (and the release timing) reveal it |
| Memory-leak: sawtooth memory, OOMKilled 137, small error bursts | Slow-burning; errors only around each kill; gets worse with traffic |
| One leaking pod climbed, its twin stayed flat until the first died | Pooled keep-alive connections stick to one pod (journal 010). "One bad pod" can really be "the whole release" |
| Rollback took 0–12 s each time and reused the old ReplicaSet | Rollback is the cheapest, safest fix: no rebuild, the old pods' recipe is still there |
| `undo` renumbers (rev 2 → 4, 5 → 7…) | History is a log of changes, not a timeline you jump back in |
| The first crash traceback named `faults.py` | Whatever the agent can read is part of the exam paper. Make planted bugs look like real ones |
| Tempo OOM at 512 Mi; fixed spec didn't apply; one block poisoned | Our own observability stack had the first real incident of the project, with three layers of cause |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| Tempo `OOMKilled` (exit 137), `helm upgrade` failed | 30-min/500 MB in-memory blocks; completing one needed > 512 Mi | 5 min / 50 MB blocks, 1 Gi limit |
| The fix didn't reach the pod | StatefulSet `OrderedReady` never replaces a pod that isn't Ready | Forced rollback: delete the pod |
| New pod still OOMKilled | One 23 MB WAL block from the old settings needed > 1 Gi to complete | Scale to 0, move it to `/var/tempo-quarantine` on the node, scale to 1 |
| Background task said exit 0 after a failure | `…; echo "exit=$?"` makes echo the last command | Save and return `rc` |
| Traceback leaked the answer | File/function names and line comments appear in tracebacks | `pricing.py`, neutral names, test guards it, version bump 0.8 → 0.9 |
| `rollout undo` warning about `last-applied-configuration` | `undo` edits the live object only | Harmless (git still holds the good version); permanent changes go through git |

## 🤔 Decisions made
- Bad releases = same code + build-arg, neutral semver tags, realistic names, runner rolls back to the recorded revision → [ADR-0017](../decisions/0017-bad-releases.md)
- Tempo: quarantine the poisoned block rather than delete it (keeps evidence, nothing lost for good)

## ✅ Check your understanding
1. Why did the crash-on-start release cause no customer errors, while the error-spike release hurt ~1 in 5 requests?
2. You fix a StatefulSet's memory limit, `helm upgrade` succeeds in changing the spec, but the pod keeps crash-looping with the old limit. What's going on?
3. During the leak, one catalog pod's memory stayed flat for two minutes. Was that pod running a good version?
4. Why must the change-cause annotation be added *after* `kubectl set image`?

<details><summary>Answers</summary>

1. With 2 replicas the rolling update allows 1 extra pod and 0 unavailable. The crashing pod never became Ready, so no old pod was removed and they served everything. The error-spike pods passed readiness (the probe never reads products), so the rollout completed and every pod served the bug.
2. With `OrderedReady`, a StatefulSet replaces a pod only after the current one is Ready; a crash-looping pod never is. `currentRevision ≠ updateRevision` shows it. Delete the pod (forced rollback) so it's recreated from the new revision.
3. No: both pods ran the leaking 0.9.1. The flat one simply received almost no requests, because callers' pooled keep-alive connections were attached to the other pod. When that pod was killed, they reconnected to the flat one, which then leaked quickly.
4. The Deployment controller copies the Deployment's annotations onto the ReplicaSet of the *current* template. Before `set image` that's the old, good revision, so it would be relabelled with the new release's change-cause.
</details>

## 💼 Interview talking points
- "I built three classic bad releases (crash on start, error spike, memory leak) from one codebase with a build-arg, rolled them out like real releases and measured each: the crash stalled safely with zero customer errors, the error spike passed every health check and failed 19–30% of requests, and the leak OOMKilled pods in a sawtooth."
- "Rollback took 0–12 seconds because Kubernetes keeps the old ReplicaSet; `rollout undo` copies its template forward as a new revision."
- "My first bad build leaked the answer: the traceback printed the file name `faults.py` and my comment on the failing line. I renamed it and added a test asserting the traceback has no giveaway words, because anything the AI under test can read is part of the exam."
- "Our trace store, Tempo, was OOMKilled during the same step. Fixing its memory limit didn't help, because a StatefulSet won't replace a crash-looping pod. I did a forced rollback, then quarantined a poisoned WAL block that needed more than 1 Gi to complete."

## ❓ Open questions / revisit later
- **Unhandled exceptions lack `request_id`/`trace_id`** (uvicorn logs them after our middleware exits): catch them in our own middleware and log with context, before Phase 4 relies on log ↔ trace links. → ✅ **fixed 2026-11-18**, see the addendum below.
- **Access-log `msg` embeds the concrete path** (`GET /products/<id> -> 500`), breaking the constant-message rule: use the route template (needs all three services and new versions).
- Tempo's memory is a 200–585 Mi sawtooth: watch it; consider sampling < 100% or the newer (non-deprecated) Tempo chart.
- Inspect the quarantined Tempo block (`/var/tempo-quarantine` on `pagerless-worker2`), then delete it.
- `increase()` reports fractional restarts (3.714): round in the runner's impact, or use `changes()`.
- `progressDeadlineSeconds` (default 600) never fired in our 2-minute runs: a longer crash scenario would show `ProgressDeadlineExceeded`.
- Bad releases for cart and gateway; a "slow release" (latency regression) variant.

## ⏭ Next step
**Phase 4.1 LLM fundamentals:** the first piece of the AI agent. Needs a decision from you first: which LLM provider and API key (it costs money).

## 🩹 Addendum 2026-11-18: crash lines now keep their context
Fixes the open question above. Done on branch `fix/logs-context` after step 4.4.

| # | Command | What it did | Result |
|---|---|---|---|
| 1 | Edit `services/{catalog,cart,gateway}/app/logs.py` (identical) | The logging middleware now catches an unhandled exception itself: logs `unhandled exception` (logger `unhandled`) with `request_id`, `trace_id`, route and `error`, marks the span ERROR with the exception, answers a plain 500. The access line uses the **route template** (`GET /products/{product_id} -> 500`), the raw path goes in a `path` field | |
| 2 | New `tests/test_logs_context.py` ×3; `uv run pytest -q` in each service | A crash line has ids; access message is the template | catalog 28, cart 28, gateway 27 passed |
| 3 | Bump versions (code changed; tags are immutable): catalog **0.10** (bad 0.10.1-3), cart **0.8**, gateway **0.7** in compose, `k8s/shop`, `k8s-up.sh`, runner scenarios, leak-guard test | | runner 26, pagerless 41 passed |
| 4 | `./scripts/k8s-up.sh` | Build, load into kind, roll out | 6 images built + loaded on both workers; 3 Deployments rolled out |
| 5 | `kubectl -n shop annotate deploy/<svc> kubernetes.io/change-cause="release <v>" --overwrite` ×3 | Name the releases in `rollout history` | catalog revision 22 = `release 0.10` |
| 6 | `uv run python -m runner validate` | New bad images on every worker? | all three "(image on all workers)" |
| 7 | 💥 `uv run python -m runner run bad-deploy-catalog-errors --jitter 0 --observe 60 --cooldown 0` | A real crash burst to look at | 214 × 5xx of 1,638 requests; rolled back; recovered after 114 s |
| 8 | LogQL `{namespace="shop", app="catalog"} \| json \| logger="unhandled"` (via Grafana's Loki proxy) | Do crash lines have context now? | **200/200 with `request_id` and `trace_id`**, `route: /products`, `error: RuntimeError: pricing rule not found for product` |
| 9 | LogQL `sum by (msg) (count_over_time(... \| logger="access" \| status=~"5.." [3m]))` | Are access messages templates? | 2 series only: `GET /products -> 500` (125), `GET /products/{product_id} -> 500` (92) |
| 10 | Tempo `/api/traces/<trace_id>` (via Grafana's proxy) | Is the trace marked failed? | catalog `GET /products` = `STATUS_CODE_ERROR` with an `exception` event; gateway spans ERROR (HTTP 500) |

**What it means:** the agent can now go from an error log line straight to its trace, and LogQL "group by message" stays small during an error burst (no per-product series).

