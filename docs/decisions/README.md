# Architecture Decision Records (ADRs)

An **ADR** is a short note recording *one* important decision: the situation, the options, what we chose, and the trade-offs. Real engineering teams use them so that six months later nobody asks "why on earth did we do this?" — and in interviews they let you explain your reasoning, not just your code.

| # | Decision | Status |
|---|---|---|
| [0001](0001-local-kind-cluster.md) | Run Kubernetes locally with kind (not cloud) | Accepted |
| [0002](0002-container-runtime.md) | Use OrbStack as the container runtime (Colima as fallback) | Accepted |
| [0003](0003-swappable-llm-provider.md) | Put the LLM behind a swappable interface | Accepted |
| [0004](0004-mvp-before-kafka.md) | Build the diagnose-only MVP before adding Kafka | Accepted |
| [0005](0005-kubectl-from-homebrew.md) | Use kubectl from Homebrew (1.37), not OrbStack's bundled 1.33 | Accepted |
| [0006](0006-pymongo-async-driver.md) | Talk to MongoDB with PyMongo's async client (not Motor, not an ODM) | Accepted |
| [0007](0007-carts-in-redis.md) | Carts in Redis (hashes, sliding TTL, AOF, atomic Lua add, retries); validated with catalog | Accepted |
| [0008](0008-gateway-rate-limiting.md) | Gateway: explicit routes, token bucket in Redis (Lua), fail-open, 502/504, /status | Accepted |
| [0009](0009-docker-compose-for-local-stack.md) | Run the local shop with Docker Compose (replaces the dev scripts) | Accepted |
| [0010](0010-shop-on-kubernetes.md) | ShopVerse on Kubernetes: StatefulSets, Secrets script, ConfigMap, seed Job, NodePort, hardening | Accepted |
| [0011](0011-load-generator.md) | Load generator: Locust, in-cluster, fast-forwarded daily curve | Accepted |
| [0012](0012-metrics-stack.md) | Metrics: own RED middleware + kube-prometheus-stack (Helm 93.3.1) + PodMonitor + dashboards as code | Accepted |
| [0013](0013-logging.md) | Logs: stdlib JSON + request IDs, Loki SingleBinary, Alloy, label policy, constant messages | Accepted |
| [0014](0014-tracing.md) | Traces: OpenTelemetry + manual httpx2 spans, OTLP → Tempo, 100% sampling, logs ↔ traces links | Accepted |
| [0015](0015-chaos-mesh.md) | Inject failures with Chaos Mesh 2.8.8, fenced to the shop namespace | Accepted |
| [0016](0016-scenario-runner.md) | Scenario runner with a sealed ground-truth record per run | Accepted |
| [0017](0017-bad-releases.md) | Bad releases: same code, a build-arg per bug, neutral version tags | Accepted |
| [0018](0018-gemini-first-provider.md) | Gemini (free tier) as the first LLM provider, over REST, with a model fallback chain | Accepted |
| [0019](0019-agent-tools-and-access.md) | Agent tools: read-only ServiceAccount, five fixed tools, guards for what RBAC can't see | Accepted |
| [0020](0020-investigation-loop.md) | Investigation loop: method-driven prompt, hard limits, final structured report | Accepted |
| [0021](0021-first-eval.md) | First eval: grader-side harness, symptom alerts, seeded plan, spaced runs | Accepted |
| [0022](0022-kafka-strimzi.md) | Kafka on kind: Strimzi operator, one KRaft node, CLI tools in their own pod | Accepted |
| [0023](0023-app-events.md) | App events: aiokafka, outbox on the order, natural ids for idempotency, dead letters | Accepted |
| [0024](0024-telemetry-pipeline.md) | Telemetry pipeline: Alloy fans out to Kafka (OTLP JSON), chaos filtered at the source | Accepted |
| [0025](0025-seasonal-baseline.md) | Seasonal baseline: per-slot median/MAD over 6 earlier days, clock-aligned season, Prometheus first | Accepted |
| [0026](0026-isolation-forest.md) | Isolation Forest: 16 shop features, unsupervised, threshold chosen on validation, graded by the runner | Accepted |
| [0027](0027-log-patterns.md) | Log patterns: structured msg first, Drain3 for error text and plain-text logs, Loki as the source | Accepted |
| [0028](0028-correlator.md) | Correlator: time grouping in a Redis sorted set, topology-based suspect ranking | Accepted |
| [0029](0029-trace-tools.md) | Trace tools for the agent, 20 % sampling, a Tempo that queries can't knock over | Accepted |
| [0030](0030-rag.md) | RAG: hand-written runbooks, Gemini embeddings, brute-force cosine over MongoDB, past incidents off in evals | Accepted |
| [0031](0031-live-ui.md) | Live reasoning UI: events callback, Redis pub/sub + history list, SSE, one static page, local only | Accepted |
| [0032](0032-remediator.md) | Remediator: four actions, a separate identity, RBAC + admission policies + code, dry runs first | Accepted |
| [0033](0033-guardrails.md) | Guardrails: per-action autonomy, one lock, 3/h budget, kill switch, rollback memory in the cluster | Accepted |
| [0034](0034-verify-revert.md) | Verify & auto-revert: gateway health before/after, undo in the same lock, in-flight record, code playbook | Accepted |
| [0035](0035-postmortems.md) | Postmortems: on every ended remediation, facts in code, one LLM call, fed to the KB | Accepted |
| [0036](0036-sre-bench-scenarios.md) | SRE-Bench scenarios: 12 faults + decoys + negatives, fingerprinted | Accepted |
| [0037](0037-sre-bench-scoring.md) | SRE-Bench scoring: 36 seeded runs, baselines, Wilson intervals, per-run correlation, MTTR after a right diagnosis | Accepted |
| [0038](0038-ablation-v2.md) | 9.3 ablation: one general prompt change, same scenarios, partitions as controls | Accepted |
| [0039](0039-helm-chart.md) | Helm chart generated from k8s/, platform charts as pinned dependencies | Accepted |
| [0040](0040-ci.md) | CI: GitHub Actions calling scripts/ci.sh (unit, chart, e2e mini-benchmark) | Accepted |
| [0041](0041-mcp-server.md) | MCP server: the agent's read-only tools, no remediation | Accepted |

## Template

```markdown
# NNNN — <Decision title>

**Date:** YYYY-MM-DD · **Status:** Proposed | Accepted | Superseded by NNNN

## Context
What situation forced a decision?

## Options considered
| Option | Pros | Cons |
|---|---|---|

## Decision
What we chose.

## Consequences
What gets easier, what gets harder, what we must watch out for.
```
