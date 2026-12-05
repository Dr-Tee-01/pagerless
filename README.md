# Pagerless 🔧

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)

**An autonomous AI SRE for Kubernetes.** Pagerless watches a microservices shop, detects failures on its own, finds the root cause with an LLM agent that reads metrics, logs, traces and Kubernetes state, fixes what is safe to fix (rollback, scale) behind guardrails, verifies the fix and undoes it if things got worse, and writes the postmortem. **SRE-Bench**, a benchmark with an answer key, red herrings and "nothing is wrong" tests, measures how well it really works.

## Results (SRE-Bench, 36 graded runs)

| | Pagerless agent | "Blame the last deploy" | "Always the most common answer" |
|---|---|---|---|
| Root cause right, all runs | **58 %** (95 % CI 42–73) | 25 % (14–41) | 25 % (14–41) |
| Red herrings (an innocent change right before the fault) | **4 / 6** | 0 / 6 | 3 / 6 |
| Bad releases | **6 / 6** | 6 / 6 | — |

<p align="center"><img src="docs/bench/bench-20261119-0907-s7/accuracy.png" width="640" alt="Accuracy with 95 % intervals: agent vs baselines"></p>

- **Detection:** the correlator's top suspect is right in 7 of 9 measured runs; a Redis outage's 91 alerts became 1 incident; seasonal baselines raise 0 false alarms on daily traffic peaks where a static threshold raised 71.
- **Repair, honestly counted:** a bad release went from 21.5 % errors to 0 % after a verified rollback; a deliberately bad fix was auto-reverted in 84 s. In the benchmark, 7 of 8 automatic actions followed a *wrong* diagnosis (harmless scale-ups the guard allowed), so MTTR is reported only after a correct one.
- **Cost:** Gemini free tier, ~10 LLM calls per investigation, median 2 minutes from fault to report.
- **Iteration (ablation, same scenarios):** two general diagnostic rules took the agent from **43 % to 67 %** on its weak scenarios (network delays 2/9 → 7/9); partition scenarios kept as controls caught a side effect that v3 fixed. [Chart](docs/bench/ablation-v1-v2-v3/README.md) · [journal](docs/journal/036-iterate.md)

Full report: [docs/bench/bench-20261119-0907-s7](docs/bench/bench-20261119-0907-s7/README.md) · how it's scored: [concept 37](docs/concepts/37-benchmark-scoring.md).

## How it works

```mermaid
flowchart TB
  subgraph shop["ShopVerse (namespace shop)"]
    gw[gateway] --> cat[catalog] --> mongo[(MongoDB)]
    gw --> cart --> redis[(Redis)]
    cart --> cat
    gw --> orders --> kafka{{Kafka}} --> payment & notifier
  end
  chaos[Chaos Mesh + bad releases<br/>SRE-Bench runner, answer key] -. faults .-> shop
  shop -- metrics / logs / traces --> obs[Prometheus · Loki · Tempo<br/>via OpenTelemetry + Alloy]
  obs -- telemetry topics --> kafka
  obs --> det[Detectors<br/>seasonal baseline · Isolation Forest · log patterns]
  det --> corr[Correlator<br/>alerts → incidents, ranked suspects]
  corr -- page --> agent[AI SRE agent<br/>read-only tools + runbook RAG]
  obs --> agent
  agent -- diagnosis --> play[Playbook in code<br/>bad release → rollback, CPU → scale]
  play --> guard[Guard<br/>risk rules · lock · budget · kill switch<br/>verify → auto-revert]
  guard -- fenced ServiceAccount<br/>+ admission policies --> shop
  guard --> pm[Postmortem<br/>facts from records, prose from the LLM]
  agent -. MCP .-> claude[Claude Desktop:<br/>"what's broken?"]
```

1. **Detect.** Seasonal baselines (median/MAD per time-of-day slot), an Isolation Forest over 16 metrics, and new-or-spiking log patterns (Drain3) raise alerts; a Redis-backed correlator groups them into incidents with ranked suspects using the service topology.
2. **Diagnose.** An LLM agent (provider-neutral interface; Gemini free tier) investigates from a *symptom* alert with 8 read-only tools (pods, deploy history, events, PromQL, LogQL, traces, service graph, runbooks), under a Kubernetes identity that cannot read secrets, exec into pods, or see the chaos tooling (the answer key).
3. **Fix, safely.** The LLM never picks actions: a playbook in code maps diagnoses to actions; a guard applies risk rules (auto / approve / never), one lock per target, an action budget, a kill switch; a separate fenced identity with RBAC on named targets plus 3 ValidatingAdmissionPolicies does the change; health is measured before and after, and a worse result is undone automatically.
4. **Learn.** Every remediation gets a blameless postmortem (numbers from Prometheus, prose from one LLM call), fed back into the knowledge base.

## Run it

**Kubernetes (local kind cluster, one command):**
```bash
./scripts/k8s-up.sh                 # cluster + images + secrets + platform + Kafka + shop + fake shoppers
open http://localhost:8008/d/shopverse   # Grafana (metrics, logs, traces); Prometheus at :8009
```

**Or with Helm** (images first, then one chart installs everything):
```bash
kind create cluster --config k8s/kind-cluster.yaml && ./scripts/build-images.sh
helm dependency build charts/pagerless
helm install pagerless charts/pagerless -n observability --create-namespace --wait --timeout 25m
```

**Investigate an incident:**
```bash
cd pagerless && uv run python -m pagerless.agent "gateway 5xx error rate above 5% for the last minute"
uv run python -m pagerless.ui        # watch the agent think, live: http://127.0.0.1:8012
```

**Run the benchmark:**
```bash
cd chaos/runner && uv run python -m runner bench new --per-scenario 3 --seed 7
uv run python -m runner bench run <id> --remediate auto && uv run python -m runner bench report <id>
```

**Ask Claude Desktop "what's broken in my cluster?":** [docs/mcp.md](docs/mcp.md).

**Just the shop, no Kubernetes:** `docker compose up -d --build`, then `curl 'localhost:8006/api/products?q=lamp&limit=3'`.

## What's inside

| Area | Stack |
|---|---|
| Shop | 6 FastAPI services (Python 3.12, uv), MongoDB, Redis (Lua for atomic stock), Kafka (Strimzi, KRaft; outbox, idempotent consumers, dead letters) |
| Platform | kind (3 nodes), Helm, kube-prometheus-stack, Loki + Alloy, Tempo, OpenTelemetry, Chaos Mesh |
| Detection | seasonal MAD baselines, scikit-learn Isolation Forest, Drain3 log templates, Redis sorted-set correlator |
| Agent | tool-calling loop with structured reports, RAG (Gemini embeddings, MongoDB), live UI over SSE, MCP server |
| Safety | least-privilege RBAC, ValidatingAdmissionPolicies (CEL), server-side dry runs, PodDisruptionBudgets, Redis locks/budgets, auto-revert |
| Evaluation | SRE-Bench: 16 scenarios, red herrings, negatives, reproducibility fingerprints, Wilson intervals, baselines |

## Docs

Every step is documented: [roadmap](docs/ROADMAP.md), [build journal](docs/journal/README.md) (every command and what it showed), [concept explainers](docs/concepts/README.md), [decision records](docs/decisions/), [cheatsheet](docs/CHEATSHEET.md), [troubleshooting log](docs/TROUBLESHOOTING.md), and a [write-up](docs/blog/pagerless.md).
