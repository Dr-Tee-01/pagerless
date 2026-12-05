# Pagerless — Roadmap

> An autonomous AI SRE for Kubernetes: it detects failures, finds the root cause, fixes them safely, and writes the postmortem — and we prove it works with a benchmark.

**How to read this:** the project is split into **phases → steps**. Every step has a *concept to learn*, *what we build*, and a *done when* check.
Tick the box when a step is done and link its journal entry.

**Status legend:** ⬜ not started · 🟨 in progress · ✅ done

---

## Milestones

| # | Milestone | What you can demo | Phase |
|---|---|---|---|
| M1 ✅ | **App runs on Kubernetes** | ShopVerse (3 services + MongoDB + Redis) running on a local cluster, with load traffic | 1 |
| M2 ✅ | **You can see everything** | Grafana dashboards with metrics, logs and traces for every request | 2 |
| M3 ✅ | **🎯 MVP: AI explains what broke** (reached 2026-11-18, 7/10) | Inject a failure → the agent writes a correct root-cause report | 4 |
| M4 ✅ | **Detects on its own** (reached 2026-11-18: 7/9 faults, 360 alerts → 9 incidents) | ML spots problems before thresholds fire; 50 alerts become 1 incident | 6 |
| M5 ✅ | **Fixes itself, safely** (reached 2026-11-19: bad release → diagnosis → verified rollback; a bad fix auto-reverted in 84 s) | Agent rolls back / scales / restarts with guardrails, verifies, auto-reverts | 8 |
| M6 ✅ | **Proven with numbers** (reached 2026-12-05: 36-run SRE-Bench, agent 58 % vs 25 % baselines; ablation v1 → v2 → v3) | SRE-Bench: MTTD, MTTR, root-cause accuracy across 200 injected failures | 9 |
| M7 ✅ | **Portfolio-ready** (reached 2026-11-29: public repo, README with charts and architecture, write-up, green CI; demo video still to record) | README with charts, demo video, blog post | 10 |

---

## Phase 0 — Foundations & setup *(week 1)*

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **0.1 Toolchain** → [journal](journal/001-toolchain.md) | What each tool is for; containers vs VMs | Install kind, helm, k9s, uv, Python 3.12; project folder + git repo | `kind`, `helm`, `uv` all print versions |
| ✅ | **0.2 Docker fundamentals** → [journal](journal/002-docker-fundamentals.md) | Images, layers, containers, multi-stage builds, registries | A "hello" FastAPI service in a container | `curl localhost:8000/health` works from a container |
| ✅ | **0.3 Kubernetes fundamentals** → [journal](journal/003-kubernetes-fundamentals.md) | Cluster, node, pod, deployment, service, namespace, kubectl | A 3-node kind cluster; deploy the hello service | You can kill a pod and watch Kubernetes recreate it |

## Phase 1 — ShopVerse: the app we'll break *(weeks 2–3)* → **M1**

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **1.1 catalog + MongoDB** → [journal](journal/004-catalog-mongodb.md) | Documents, collections, indexes, data modelling | `catalog` service with product CRUD and search | Search products via API; index used (`explain()`) |
| ✅ | **1.2 cart + Redis** → [journal](journal/005-cart-redis.md) | Redis data structures, TTL, in-memory trade-offs | `cart` service storing carts in Redis hashes | Cart expires after TTL; survives service restart |
| ✅ | **1.3 gateway** → [journal](journal/006-gateway.md) | API gateways, health checks, token-bucket rate limiting | `gateway` routing to catalog/cart, rate limit in Redis | 429 returned when limit is exceeded |
| ✅ | **1.4 Docker Compose** → [journal](journal/007-docker-compose.md) | Multi-container apps, networks, volumes | Whole app runs with `docker compose up` | End-to-end request works locally |
| ✅ | **1.5 Move to Kubernetes** → [journal](journal/008-shop-on-kubernetes.md) | Manifests, ConfigMaps, Secrets, probes, resource limits, StatefulSets | k8s manifests for all services + MongoDB + Redis | App runs on kind; liveness/readiness probes pass |
| ✅ | **1.6 Load generator** → [journal](journal/009-load-generator.md) | Realistic traffic, RPS, latency percentiles | Locust simulating shoppers with a daily pattern | Steady traffic visible in logs |

## Phase 2 — Observability *(week 4)* → **M2**

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **2.1 Metrics** → [journal](journal/010-metrics.md) | RED/USE metrics, Prometheus pull model, PromQL, Helm | Metrics in every service; kube-prometheus-stack; Grafana dashboard | Dashboard shows RPS, error rate, p95 latency per service |
| ✅ | **2.2 Logs** → [journal](journal/011-logs.md) | Structured (JSON) logging, log levels, Loki labels | JSON logs everywhere; Loki + log queries in Grafana | Find all errors for one service in the last 5 min |
| ✅ | **2.3 Traces** → [journal](journal/012-traces.md) | Distributed tracing, spans, context propagation, OpenTelemetry | OTel in every service; Tempo | One request visible as a trace across gateway → catalog → MongoDB |

## Phase 3 — Breaking things on purpose *(week 5)*

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **3.1 Chaos Mesh** → [journal](journal/013-chaos-mesh.md) | Chaos engineering, CRDs, blast radius | Install Chaos Mesh; pod-kill + latency experiments | You see the failure in Grafana |
| ✅ | **3.2 Scenario runner** → [journal](journal/014-scenario-runner.md) | Ground truth, reproducible experiments | Script that injects a random fault and records what/when/where in MongoDB | Every injected fault has a ground-truth record |
| ✅ | **3.3 Bad deploys** → [journal](journal/015-bad-deploys.md) | Rollouts, ReplicaSets, rollback, image tags | A "v2" of a service with a memory leak / bad config | `kubectl rollout undo` fixes it manually |

## Phase 4 — Agent v0: diagnose only *(week 6)* → **🎯 M3 MVP**

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **4.1 LLM fundamentals** → [journal](journal/016-llm-fundamentals.md) | Tokens, tool calling, structured output, provider abstraction | LLM client that can switch providers (Gemini API + mock; Ollama later, ADR-0018) | Same prompt works with both providers |
| ✅ | **4.2 Agent tools** → [journal](journal/017-agent-tools.md) | Kubernetes RBAC (read-only ServiceAccount), PromQL & LogQL from code | Tools: `query_metrics`, `search_logs`, `get_pods`, `get_deploy_history` | Each tool returns correct data in isolation |
| ✅ | **4.3 Investigation loop** → [journal](journal/018-investigation-loop.md) | Agent loops, hypotheses, evidence, confidence | Agent that writes a root-cause report | Correct root cause for 3 scenario types |
| ✅ | **4.4 First eval** → [journal](journal/019-first-eval.md) | Why evals matter; accuracy vs ground truth | Script: inject → wait → compare agent's answer to ground truth | Accuracy number printed for 10 runs: **7/10** |

## Phase 5 — Kafka *(weeks 7–8)*

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **5.1 Kafka fundamentals** → [journal](journal/020-kafka-fundamentals.md) | Topics, partitions, offsets, consumer groups, KRaft, Strimzi operator | Kafka on kind via Strimzi; produce/consume from CLI | Two consumers in one group split partitions |
| ✅ | **5.2 App events** → [journal](journal/021-app-events.md) | Event-driven design, idempotency, at-least-once delivery | `orders`, `payment` (mock), `notifier` services | Order → event → notification, no duplicates on retry |
| ✅ | **5.3 Telemetry pipeline** → [journal](journal/022-telemetry-pipeline.md) | OTel Collector exporters, fan-out, replay | Logs/metrics/k8s events/deploys → Kafka topics | Replay last hour of telemetry from Kafka |

## Phase 6 — ML detection *(weeks 8–9)* → **M4**

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **6.1 Baselines** → [journal](journal/023-baselines.md) | Seasonality, z-scores, why static thresholds fail | Seasonal baseline detector on metrics | Flags injected latency; ignores normal peaks |
| ✅ | **6.2 Isolation Forest** → [journal](journal/024-isolation-forest.md) | Unsupervised anomaly detection, precision/recall | Multivariate metric detector | Precision/recall measured vs ground truth |
| ✅ | **6.3 Log templates** → [journal](journal/025-log-patterns.md) | Log parsing with Drain3, rare-pattern detection | "New or suddenly frequent log pattern" detector | Detects `Connection refused` burst |
| ✅ | **6.4 Correlator** → [journal](journal/026-correlator.md) | Alert grouping, service dependency graph, Redis sliding windows | Groups anomalies into incidents | 50 alerts → 1 incident with ranked suspects |

## Phase 7 — Smarter agent *(week 10)*

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **7.1 Traces + service graph tools** → [journal](journal/027-trace-tools.md) | Following a failing request across services | `get_traces`, `get_service_graph` tools | Agent separates cause from downstream symptoms |
| ✅ | **7.2 RAG** | Embeddings, chunking, vector search in MongoDB | Runbooks + past incidents searchable by the agent | Accuracy improves on the eval vs Phase 4 |
| ✅ | **7.3 Live reasoning UI** | Server-Sent Events, Redis pub/sub | Dashboard showing the agent's investigation live | You can watch it think during a chaos run |

## Phase 8 — Safe remediation *(week 11)* → **M5**

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **8.1 Remediator** | Least privilege, RBAC for write actions | Allow-listed actions: rollback, restart, scale, drain | Agent can only do those 4 things (verified) |
| ✅ | **8.2 Guardrails** | Distributed locks, rate limits, blast radius, autonomy levels | Redis locks, action budget, `observe/approve/auto` modes | Unsafe actions are refused and escalated |
| ✅ | **8.3 Verify & auto-revert** | Closed-loop control, health verification | Check health after each action; undo if worse | A deliberately bad fix gets auto-reverted |
| ✅ | **8.4 Postmortems** | Blameless postmortems, incident timelines | Auto-written postmortem stored + fed back to RAG | Postmortem generated for every resolved incident |

## Phase 9 — SRE-Bench *(week 12)* → **M6**

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **9.1 Scenarios** | Test design, red herrings, negative tests | All 12 failure scenarios | Each scenario reproducible |
| ✅ | **9.2 Scoring** → [journal](journal/035-scoring.md) · [report](bench/bench-20261119-0907-s7/README.md) | MTTD, MTTR, top-k accuracy, baselines | Benchmark runner + charts | Report generated for 36 runs (the 12 scenarios that page × 3; free tier over several days: user's choice 2026-11-19; was 200) |
| ✅ | **9.3 Iterate** → [journal](journal/036-iterate.md) · [chart](bench/ablation-v1-v2-v3/README.md) | Ablation studies (what helped, by how much) | Agent v1 → v2 → v3 comparison | Chart showing accuracy improvements |

## Phase 10 — Production polish & showcase *(weeks 13–14)* → **M7**

| | Step | Concept to learn | What we build | Done when |
|---|---|---|---|---|
| ✅ | **10.1 Helm charts** → [journal](journal/037-helm-chart.md) | Templating, values, releases | One Helm chart installs everything | `helm install pagerless` on a fresh cluster works |
| ✅ | **10.2 CI** → [journal](journal/038-ci.md) | GitHub Actions, building images, kind in CI | Tests + mini-benchmark on every PR | Green CI badge |
| ✅ | **10.3 MCP server** → [journal](journal/039-mcp-server.md) | Model Context Protocol | Ask Claude "what's broken in my cluster?" | Works from Claude Desktop |
| ✅ | **10.4 Showcase** → [journal](journal/040-showcase.md) | Telling the story | README with numbers, architecture diagram, demo video, blog | Published |

---

## Machine budget (your Mac: 16 GB RAM, 10-core Apple Silicon)

The full stack is heavy. Rough memory plan for the container runtime:

| Component | ~RAM |
|---|---|
| kind cluster (3 nodes) + system pods | 2 GB |
| ShopVerse services + MongoDB + Redis | 1.5 GB |
| Prometheus + Grafana + Loki + Tempo | 2.5 GB |
| Kafka (1 broker, Strimzi) | 1.5 GB |
| Chaos Mesh + agent + detectors | 1 GB |
| **Total** | **~8.5 GB** |

That leaves ~7 GB for macOS, your editor and browser. **Run the LLM via API, not locally**, once the full stack is up (a local model needs 4–8 GB more). Keep low-retention settings on Prometheus/Loki.

## Cost

Everything is free/open source **except the LLM API** (pay-per-use, no subscription). Expected total: **~$0–30** for the whole project. Set a spending cap in the provider console. See `docs/decisions/0003-swappable-llm-provider.md`.
