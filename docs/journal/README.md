# Build Journal

One entry per roadmap step, numbered in the order we did them. Each entry is a complete record: you should be able to rebuild that step from the entry alone.

## Entries

| # | Date | Step | Summary |
|---|---|---|---|
| [000](000-project-kickoff.md) | 2026-11-16 | Kickoff | Chose the project, scope, tools, costs; checked the machine |
| [001](001-toolchain.md) | 2026-11-16 | 0.1 Toolchain | Installed kind, helm 4, k9s, uv + Python 3.12; folder layout; git repo |
| [036](036-iterate.md) | 2026-12-05 | 9.3 Iterate | ablation on the same scenarios with partitions as controls: **v1 43 % → v2 67 %** (delays 2/9 → 7/9; intervals overlap: likely better, not proven); controls caught v2 calling real cuts "latency" → **v3** counts successful calls (clear cuts 4/4); v2 ≈ v3 at n=8, v3 ships; survived sleep, overloads, a slow hotspot, 2 Gemini outages. **Phase 9 done, 🎯 M6: all 40 steps done** |
| [040](040-showcase.md) | 2026-11-29 | 10.4 Showcase | README with results + architecture (Mermaid), write-up; every commit rewritten to Tirth Chaudhari (Dr-Tee-01 noreply), Claude co-author lines removed, a private name scrubbed from history; full-history secret scan; **public at github.com/Dr-Tee-01/pagerless**, green CI |
| [039](039-mcp-server.md) | 2026-11-29 | 10.3 MCP server | the agent's read-only tools + `cluster_overview` over MCP (no remediation); in-memory and live stdio tests; added to Claude Desktop (repo folder must stay on `main`) |
| [038](038-ci.md) | 2026-11-29 | 10.2 CI | GitHub Actions calling `scripts/ci.sh` (unit 272 tests, chart drift/lint, e2e mini-benchmark); found a test I broke, a macOS-only `mktemp`, and kind's inotify limits; **all green, fresh-cluster install + chaos scenario recovered in 76 s** |
| [037](037-helm-chart.md) | 2026-11-29 | 10.1 Helm chart | chart generated from k8s/ (drift-checked), 6 pinned dependencies, random kept passwords, `build-images.sh`; 231 objects; **`helm install` works on a fresh cluster**. **Phase 10 done, 🎯 M7** |
| [035](035-scoring.md) | 2026-11-24 | 9.2 Scoring | 36 seeded runs over 5 days (free tier), baselines, Wilson intervals: **agent 21/36 = 58 % (42–73) vs 25 % for both baselines**; red herrings 4/6 vs 0/6 for "blame the last rollout"; weak spot: delay read as partition/CPU; correlator top-1 7/9 (48 h retention → per-run, "not measured"); **1 real fix, 7 actions after wrong diagnoses**; survived an overload, a port clash, a Google outage, 2 Mac restarts, lid sleep and a revoked key |
| [034](034-scenarios.md) | 2026-11-19 | 9.1 Scenarios | 16 scenarios: 12 faults (2 new), 2 red herrings (innocent decoy changes), 2 negatives ("none"); repro batch 2×16 runs: **v1 9/16 → v2 15/16** (re-scored from saved impacts: sampling blips, traffic-dependent bystanders, band edge) → v3 measures not-ready duration; final 15/16 with 1 explained |
| [033](033-postmortems.md) | 2026-11-19 | 8.4 Postmortems | written on every ended remediation: facts from records + Prometheus customer-impact window, prose from 1 LLM call (template fallback), Markdown + KB (incidents only, off in evals); "31 s of errors" (really ~2 min) → measured impact; ratio gaps → `or vector(0)`. **Phase 8 done, 🎯 M5** |
| [032](032-verify-revert.md) | 2026-11-19 | 8.3 Verify & auto-revert | health before/after (gateway 5xx + p95, settle 60 s), undo in the same lock, playbook in code, `agent --remediate`; **deliberately bad fix: errors 0 → 24 %, undone automatically in 84 s**; closed loop: bad release → diagnosis in 16 s → rollback verified 21.5 % → 0 %; container VM froze mid-action → bad state 8 h → durable in-flight record |
| [031](031-guardrails.md) | 2026-11-18 | 8.2 Guardrails | observe/approve/auto + risk rules, one Redis lock (owner-only release), Lua budget 3/h + 10 min cooldown, kill switch, escalations on the live page; **every unsafe request refused + escalated live**; observe mode caught a rollback that would have redeployed the bad release → rollback memory annotation |
| [030](030-remediator.md) | 2026-11-18 | 8.1 Remediator | separate identity + RBAC (named targets) + 3 ValidatingAdmissionPolicies (CEL) + allow-list code; **`verify`: 25/25 (9 RBAC, 8 admission, 3 code refusals; dry runs)**; live scale/restart/rollback/drain, 0 errors; bad release 19 % errors → rollback in 14 s; drain bug (terminating pods count as available) fixed |
| [029](029-live-ui.md) | 2026-11-18 | 7.3 Live UI | `investigate(events=…)` → Redis pub/sub + history → FastAPI SSE → one static page; **live: catalog +300 ms → agent paged, page showed every step, `network_latency → catalog` in 18 s with CPU ruled out**; escaped arrows + missing "ruled out" fixed. **Phase 7 done** |
| [028](028-rag.md) | 2026-11-18 | 7.2 RAG | 9 runbooks → 23 sections, Gemini embeddings, cosine search over MongoDB, `search_knowledge` tool, answer-key guard; **eval 8/10 (root-cause service 10/10) vs 7/10, but the agent called the KB 0 times**: gain = 7.1 traces + noise; a previous run's rollback read as a release |
| [027](027-trace-tools.md) | 2026-11-18 | 7.1 Trace tools | `get_traces` (deepest failing span, self time) + `get_service_graph`; Tempo OOM fixed (20 % sampling, time-bounded fetches, query limits, GOMEMLIMIT: peak 881 → 268 MiB); live: latency localised to catalog via traces (but a restart read as a release → `last_change_kind`), **partition cart↔redis ✅ with victims named** |
| [026](026-correlator.md) | 2026-11-18 | 6.4 Correlator | Redis sorted-set time grouping + topology ranking; **Redis outage: 91 alerts → 1 incident, suspect #1 redis**; morning: 360 alerts → 9 incidents, 7/9 faults detected, 0 split, top suspect 5/9; Loki limits (series, proxy timeout, gRPC size) worked around; 🎯 M4 |
| [025](025-log-patterns.md) | 2026-11-18 | 6.3 Log patterns | `app · level · msg` + Drain3 for free text; new/spike rules vs the previous hour; Redis down → 1 window, ~25 new patterns; **process kill → `Connection refused` flagged as new within its minute**; DNS failure vs refused told apart |
| [024](024-isolation-forest.md) | 2026-11-18 | 6.2 Isolation Forest | 16-feature IsolationForest graded by the runner; threshold chosen on validation; **held-out precision 100 %, recall 22 %** (misses bad deploys/CPU: contamination + drift); the 6.1 baseline catches the error-spike releases it misses |
| [023](023-baselines.md) | 2026-11-18 | 6.1 Baselines | seasonal baseline (median/MAD per time-of-day slot, z > 4 in 2 of 3); shoppers' day on the wall clock; **injected +300 ms flagged in 61 s on exactly the 3 affected services**; traffic 0 false alarms vs 71 for a static line; caught the Mac throttling at 2 % battery |
| [022](022-telemetry-pipeline.md) | 2026-11-18 | 5.3 Telemetry pipeline | Alloy fans out logs/metrics/k8s events/deploys to 4 Kafka topics (OTLP JSON, 2 h); chaos events dropped at the source (11 injected, 11 dropped); **last hour replayed: 61 min of metrics, 112k log lines**; Kafka time ≠ event time; a collector restart re-ships history (19% duplicates); metric types lost (open) |
| [021](021-app-events.md) | 2026-11-18 | 5.2 App events | orders / payment (mock) / notifier over Kafka; Idempotency-Key, outbox, natural ids, dead letters, traces across Kafka; **full consumer-group rewind: 23 orders replayed, 0 charged twice, 46 duplicate notifications recognised**; payment limit fixed after real cart sizes |
| [020](020-kafka-fundamentals.md) | 2026-11-18 | 5.1 Kafka fundamentals | Strimzi 1.3.1 + Kafka 4.3.1 (one KRaft node, +1.2 GiB); keyed events keep per-key order; **2 consumers split 3 partitions (2+1)**, a 4th sits idle; CLI tools inside the broker OOMKilled it → `kafka-client` pod |
| [019](019-first-eval.md) | 2026-11-18 | 4.4 First eval | grader-side harness (separate agent process, symptom alerts, seeded plan, 780 s spacing); **7/10 (70%)**: bad deploys 3/3, partitions 3/3, delay 1/2, CPU stress 0/2 (its alert was false); 3 runs lost to a working-tree edit, re-run on the same commit; 🎯 M3 |
| [018](018-investigation-loop.md) | 2026-11-17 | 4.3 Investigation loop | symptom alert → tools → structured report; live: bad_deploy ✅, partition ⚠️ (called latency) → prompt fix → ✅, latency ✅ (but with evidence left over from the previous run); misleading ReplicaSet age fixed in the tool; 32-55 k tokens per investigation |
| [017](017-agent-tools.md) | 2026-11-17 | 4.2 Agent tools | read-only ServiceAccount in `shop` (6 yes / 10 no, live 403s); 5 tools as the agent; found and closed 2 leaks RBAC can't see (Chaos Mesh events in `shop`, chaos pods via `max by (pod)`); JSON-safe result caps |
| [016](016-llm-fundamentals.md) | 2026-11-17 | 4.1 LLM fundamentals | `pagerless/` project; provider-neutral `LLMClient`, Gemini REST + mock + fallback chain; free tier hit 429 (20/day/model) on call 1 → flash-lite; tool calling picked the crashing pod; structured diagnosis `bad_deploy`/`catalog`; check-secrets guards API keys |
| [015](015-bad-deploys.md) | 2026-11-17 | 3.3 Bad deploys | catalog 0.9.1 leak / 0.9.2 errors / 0.9.3 crash, rolled out and rolled back (0–12 s); crash stalled safely (0 errors), error spike passed every check (19–30% failed), leak OOMKilled in a sawtooth; traceback leaked the answer → `pricing.py` + test; runner v0.2 `bad_deploy`; Tempo OOM → smaller blocks, 1 Gi, StatefulSet forced rollback, quarantined block |
| [014](014-scenario-runner.md) | 2026-11-17 | 3.2 Scenario runner | gate → jitter → record → inject → observe → remove → recover → impact → cool-down; answer key in `sre_bench.ground_truth`; catalog↔mongo partition = worst so far; 30 s windows cut measured recovery lag 61 s → 21 s; opaque names |
| [013](013-chaos-mesh.md) | 2026-11-17 | 3.1 Chaos Mesh | Chaos Mesh fenced to `shop`; pod-kill, network delay, partition, CPU stress, each with a fingerprint; MongoDB looked slow but was innocent; chaos found a retry-budget bug (504 → honest 503, p95 10 s → 2.4 s) |
| [012](012-traces.md) | 2026-11-17 | 2.3 Traces | OpenTelemetry in every service (+ manual httpx2 spans) → Tempo; logs ↔ traces linked; one add-to-cart = 9 spans in 6 ms; 504s explained as ConnectTimeout (ICMP rate limit + SYN retries); observability now installs first. **Phase 2 done, M2 ✅** |
| [011](011-logs.md) | 2026-11-17 | 2.2 Logs | JSON logs + request IDs across services; Loki + Alloy via Helm; follow one request in one query; errors grouped by constant messages; Job immutability + tag-reuse lessons |
| [010](010-metrics.md) | 2026-11-17 | 2.1 Metrics | RED metrics in every service; kube-prometheus-stack via Helm; ShopVerse dashboard as code (fixed 2 dashboard bugs); 3 incidents with distinct metric fingerprints; proved readiness only steers NEW connections |
| [009](009-load-generator.md) | 2026-11-17 | 1.6 Load generator | Locust shoppers + fast-forwarded daily curve in-cluster (6,308 req/day, 0 failures); capacity ~1,150 rps, gateway CPU is the bottleneck; pod crashes under load cost 0 failures, both gateways 3%. **Phase 1 done, M1 ✅** |
| [008](008-shop-on-kubernetes.md) | 2026-11-17 | 1.5 Kubernetes | whole shop on kind: StatefulSets + PVCs, Secrets (DBs now need passwords), ConfigMap, seed Job, hardened pods, NodePort → :8007; drain → 40 s outage (local disk); rebuild script, from nothing in 64 s |
| [007](007-docker-compose.md) | 2026-11-17 | 1.4 Docker Compose | whole shop with one command, healthcheck-ordered (24 s); idempotent seed job; declarative updates; restart policies & PID 1; down vs down -v (fresh shop in 18 s) |
| [006](006-gateway.md) | 2026-11-17 | 1.3 gateway | front door with explicit routes + own-cart-only; Redis token bucket (exactly 20 of 100 concurrent); 502/503/504 under frozen/stopped catalog; limiter fails open |
| [005](005-cart-redis.md) | 2026-11-17 | 1.2 cart + Redis | cart on Redis hashes + sliding TTL; found & fixed a stock race (Lua) and a stale-connection bug (retry/backoff); AOF survives restarts; catalog-down degradation |
| [004](004-catalog-mongodb.md) | 2026-11-17 | 1.1 catalog + MongoDB | catalog CRUD/search API; 5,000 seeded products; explain(): 51 vs 5,000 docs read; DB outage → fast 503; volume survives; container networking |
| [003](003-kubernetes-fundamentals.md) | 2026-11-17 | 0.3 Kubernetes | 3-node kind cluster (k8s 1.37); hello ×3 behind a Service; self-healing, scaling, rolling update, preStop fix for rollout errors, bad deploy + rollback |
| [002](002-docker-fundamentals.md) | 2026-11-16 | 0.2 Docker | hello FastAPI service; multi-stage non-root image; build cache 6 min → 5 s; 4 failure experiments; port 8080 clash with orderbook |

---

## Entry template

Copy this for every new entry: `NNN-short-name.md`

```markdown
# NNN — <Step name>

**Date:** YYYY-MM-DD · **Roadmap step:** X.Y · **Time spent:** ~Nh

## 🎯 Goal
What this step is trying to achieve, in one or two sentences.

## 🧠 Concepts learned
- **Concept** — one-line summary → [full explainer](../concepts/NN-concept.md)

## 🛠 What we built
| File | What it does |
|---|---|
| `path/to/file` | ... |

## ⌨️ Commands run (in order)
```bash
command --flag   # what it does and why
```

## 👀 What we observed
Output, screenshots, numbers. What "working" looked like.

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| ... | ... | ... |
(Also copied to TROUBLESHOOTING.md)

## 🤔 Decisions made
- Chose X over Y because ... → [ADR-NNNN](../decisions/NNNN-name.md)

## ✅ Check your understanding
1. Question?
2. Question?
3. Question?
<details><summary>Answers</summary>

1. ...
</details>

## 💼 Interview talking points
- "I ..."

## ❓ Open questions / revisit later
-

## ⏭ Next step
X.Y — ...
```
