# Concepts

Plain-English explainers, written the first time each concept comes up while building. Each one follows the same shape: **what it is → analogy → how it works → how Pagerless uses it → code/commands → common mistakes → interview questions**.

## Written so far

| # | Concept | Introduced in step |
|---|---|---|
| [01](01-sre-basics.md) | SRE basics: incidents, SLOs, MTTD/MTTR, postmortems | Kickoff |
| [02](02-toolchain-and-containers.md) | The toolchain, and containers vs virtual machines | 0.1 |
| [03](03-git-basics.md) | Git basics: repos, staging, commits, branches, amend | 0.1 |
| [04](04-docker-images-and-dockerfiles.md) | Docker: images, layers, build cache, multi-stage, ports, env vars, non-root | 0.2 |
| [05](05-kubernetes-basics.md) | Kubernetes: cluster, nodes, pods, Deployments, ReplicaSets, Services, probes, limits, rollouts | 0.3 |
| [06](06-mongodb.md) | MongoDB: documents, collections, indexes, explain(), aggregation, volumes, container networking | 1.1 |
| [07](07-redis.md) | Redis: data structures, TTL, atomicity & races, Lua, AOF persistence, eviction, connection-pool retries | 1.2 |
| [08](08-api-gateway-and-rate-limiting.md) | API gateway, token-bucket rate limiting, fail-open, 502/503/504, timeout layering, request IDs | 1.3 |
| [09](09-docker-compose.md) | Docker Compose: service networking, healthcheck ordering, one-off jobs, declarative updates, down vs down -v, restart policies, PID 1 | 1.4 |
| [10](10-kubernetes-for-a-real-app.md) | Kubernetes for a real app: StatefulSets, PVCs, ConfigMaps, Secrets, Jobs, NodePort, hardening, drain | 1.5 |
| [11](11-load-testing.md) | Load testing: Locust, think time, RPS, p50/p95/p99, Little's law, saturation, CPU throttling | 1.6 |
| [12](12-metrics-prometheus-grafana.md) | Metrics: Prometheus pull model, metric types, RED & USE, PromQL, cardinality, PodMonitor, Grafana as code, Helm | 2.1 |
| [13](13-logs-loki.md) | Logs: structured JSON, levels, request IDs, Loki labels vs text, Alloy, LogQL | 2.2 |
| [14](14-traces-opentelemetry-tempo.md) | Traces: spans, traceparent propagation, OpenTelemetry, OTLP, Tempo, TraceQL, sampling, linking signals | 2.3 |
| [15](15-chaos-engineering.md) | Chaos engineering: Chaos Mesh CRDs, blast radius, namespace fence, failure fingerprints, retry budgets | 3.1 |
| [16](16-ground-truth-and-scenarios.md) | Ground truth: scenario lifecycle, steady-state gate, jitter, answer-key vocabulary, keeping it secret | 3.2 |
| [17](17-rollouts-and-rollbacks.md) | Rollouts & rollbacks: revisions = ReplicaSets, rolling-update maths, stuck rollouts, change-cause, OOMKilled, StatefulSet forced rollback | 3.3 |
| [18](18-llm-fundamentals.md) | LLM fundamentals: tokens, statelessness, tool calling, structured output, quotas & retries, provider abstraction | 4.1 |
| [19](19-rbac-and-agent-tools.md) | RBAC & agent tools: ServiceAccounts, allow-only roles, `auth can-i`, leak paths RBAC doesn't cover, tool design for models | 4.2 |
| [20](20-agent-loops.md) | Agent loops: method-driven prompts, hard limits, final structured report, validation, evidence contamination | 4.3 |
| [21](21-evals.md) | Evals: grader/agent separation, symptom alerts, seeded plans, spacing, versioned prompts, reading accuracy, overfitting | 4.4 |
| [22](22-kafka.md) | Kafka: topics, partitions, keys, offsets, consumer groups, lag, KRaft, Strimzi | 5.1 |
| [23](23-event-driven.md) | Event-driven design: commands vs events, idempotency keys, outbox, at-least-once, dead letters, traces across Kafka | 5.2 |
| [24](24-telemetry-pipeline.md) | Telemetry pipelines: fan-out, OTLP, batching limits, replay by time, two clocks | 5.3 |
| [25](25-baselines.md) | Baselines: seasonality, slots, robust z-scores (median/MAD), floors, k-of-n, look-ahead, why static thresholds fail | 6.1 |
| [26](26-isolation-forest.md) | Isolation Forest, precision/recall trade-off, counting pitfalls, validation vs held-out, contamination, drift | 6.2 |
| [27](27-log-patterns.md) | Log patterns: templates, Drain, masking, structured logs as templates, new vs spike | 6.3 |
| [28](28-correlation.md) | Correlation: time grouping, Redis sorted sets as sliding windows, dependency graphs, victims vs causes | 6.4 |
| [29](29-traces-for-diagnosis.md) | Traces for diagnosis: error path, deepest failing span, self time, service graphs, sampling, bounded queries | 7.1 |
| [30](30-rag.md) | RAG: chunking, embeddings and task types, cosine similarity, brute-force vs indexed vector search, leakage | 7.2 |
| [31](31-live-streams.md) | Live streams: Redis pub/sub vs lists vs Kafka, Server-Sent Events vs WebSockets, subscribe-before-history | 7.3 |
| [32](32-least-privilege-automation.md) | Least privilege for automation: three fences, RBAC limits, ValidatingAdmissionPolicy + CEL, dry runs, eviction vs delete, PodDisruptionBudgets, rollback renumbering | 8.1 |
| [33](33-guardrails.md) | Guardrails: autonomy levels, risk rules, distributed locks, atomic budgets, kill switches, escalation, rollback memory | 8.2 |
| [34](34-closed-loop-remediation.md) | Closed-loop remediation: health before/after, settle time, thresholds, undo, stuck rollouts, crash-safe verification, playbooks | 8.3 |
| [35](35-postmortems.md) | Blameless postmortems: facts from records, prose from a model, customer impact from metrics, KB admission | 8.4 |
| [36](36-benchmark-design.md) | Benchmark design: coverage, red herrings, negative tests, reproducibility fingerprints | 9.1 |
| [37](37-benchmark-scoring.md) | Scoring a benchmark: accuracy with intervals, baselines, MTTD/MTTR, measure only what still exists | 9.2 |
| [38](38-ablation.md) | Ablation studies: one change, same exam, controls, intervals | 9.3 |
| [39](39-helm-charts.md) | Helm charts: templates, values, pinned dependencies, CRD order, hooks, stable passwords | 10.1 |
| [40](40-ci.md) | Continuous integration: jobs, runners, secrets, CI logic in a script you can run locally | 10.2 |
| [41](41-mcp.md) | MCP: one plug between AI apps and tools; read-only by design | 10.3 |

## Coming up (in roadmap order)

| Phase | Concepts |
|---|---|
| 0 | Containers vs VMs · Docker images & layers · Kubernetes architecture · Pods, Deployments, Services |
| 1 | MongoDB data modelling & indexes · Redis data structures & TTL · Rate limiting (token bucket) · ConfigMaps/Secrets · Probes · StatefulSets |
| 2 | RED & USE metrics · Prometheus & PromQL · Structured logging & Loki · Distributed tracing & OpenTelemetry · Helm |
| 3 | ✅ Chaos engineering · CRDs & operators · Rollouts & rollbacks |
| 4 | ✅ LLM tool calling · Structured output · Agent loops · Kubernetes RBAC · Evals |
| 5 | Kafka: topics, partitions, offsets, consumer groups · Event-driven design · Idempotency · Delivery guarantees |
| 6 | Time-series anomaly detection · Isolation Forest · Precision/recall · Log template mining · Alert correlation |
| 7 | Embeddings & vector search · RAG · Server-Sent Events · Redis pub/sub |
| 8 | Least privilege · Distributed locks · Closed-loop remediation · Blameless postmortems |
| 9 | Benchmark design · Ablation studies |
| 10 | Helm charts · CI/CD with GitHub Actions · MCP |

---

## Concept template

```markdown
# NN — <Concept>

## In one sentence
## Analogy
## How it works
## How Pagerless uses it
## Code / commands
## Common mistakes
## Interview questions
<details><summary>Answers</summary></details>
## Go deeper (optional links)
```
