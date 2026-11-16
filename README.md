# Pagerless 🔧

**An autonomous AI SRE for Kubernetes.** It watches a microservices system, detects failures on its own, finds the root cause, fixes it safely (rollback, restart, scale), verifies the fix, and writes the postmortem — and **SRE-Bench** proves how well it works.

> 🚧 Work in progress — currently at **Phase 0: Foundations**. See the [roadmap](docs/ROADMAP.md).

## How it works (target architecture)

```
ShopVerse microservices (MongoDB · Redis · Kafka) on Kubernetes
        │  ▲
  telemetry │  chaos faults (Chaos Mesh)
        ▼  │
OpenTelemetry → Prometheus · Loki · Tempo → Kafka
        │
ML anomaly detectors → correlator (alerts → incidents)
        │
AI SRE agent (tools + RAG over runbooks & past incidents) → root cause
        │
Remediator (RBAC, guardrails, verify & auto-revert) → postmortem
```

## Results

*Coming in Phase 9 (SRE-Bench): MTTD, MTTR, root-cause accuracy, fix success rate, harmful-action rate, cost per incident.*

## Docs

The whole build is documented step by step in [docs/](docs/README.md): roadmap, build journal, concept explainers, decision records, cheatsheet and troubleshooting log.
