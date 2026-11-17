# Pagerless 🔧

**An autonomous AI SRE for Kubernetes.** It watches a microservices system, detects failures on its own, finds the root cause, fixes it safely (rollback, restart, scale), verifies the fix, and writes the postmortem — and **SRE-Bench** proves how well it works.

> 🚧 Work in progress — currently in **Phase 1: ShopVerse** (**Phase 1 complete**: catalog, cart and gateway on Docker Compose and Kubernetes, with always-on fake shoppers; next: observability). See the [roadmap](docs/ROADMAP.md).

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

## Run it

```bash
docker compose up -d --build      # the whole ShopVerse shop, healthy in ~20 s
curl 'localhost:8006/api/products?q=lamp&limit=3'
curl localhost:8006/api/cart -H 'X-User-Id: priya'
docker compose down               # stop (data kept); add -v for a fresh shop
```

Or on Kubernetes (local kind cluster, 3 nodes):

```bash
./scripts/k8s-up.sh               # cluster + images + secrets + shop + fake shoppers, from nothing in ~1 min
curl localhost:8007/status
kubectl -n loadgen logs deploy/loadgen --tail=-1 | grep summary   # the shoppers' heartbeat
```

## Results

*Coming in Phase 9 (SRE-Bench): MTTD, MTTR, root-cause accuracy, fix success rate, harmful-action rate, cost per incident.*

## Docs

The whole build is documented step by step in [docs/](docs/README.md): roadmap, build journal, concept explainers, decision records, cheatsheet and troubleshooting log.
