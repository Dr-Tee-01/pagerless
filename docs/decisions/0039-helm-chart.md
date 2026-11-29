# 0039 — Helm chart generated from k8s/, platform charts as pinned dependencies

**Date:** 2026-11-29 · **Status:** Accepted

## Context
Step 10.1: one Helm chart installs everything, on a fresh cluster. `k8s-up.sh` applies 5 kustomize folders and 6 Helm charts in a careful order.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Source of truth | **`k8s/` stays it; `charts/pagerless/build.py` generates the templates** (+ `--check` in CI) | Hand-written chart; move everything into the chart | No second copy to drift; k8s-up.sh keeps working; the dashboard JSON pattern already works this way |
| Platform | **Umbrella chart: 6 pinned dependencies, each switchable** | helmfile; separate installs | "One chart"; versions identical to k8s-up.sh |
| Namespaces | **Release in `observability`; our parts keep shop/kafka/pagerless/loadgen; Chaos Mesh and Strimzi run in the release namespace** | Per-namespace releases | Subcharts can't pick a namespace; Strimzi gets `watchNamespaces: [kafka]` |
| Stable names | **`fullnameOverride` for loki/tempo/alloy** | Change every address | Alloy, Grafana and shop-config point at `loki.observability`, `tempo.observability` |
| Passwords | **Random on install, kept with `lookup`, `resource-policy: keep`**; `secrets.create=false` uses the script's | Values in git; required input | Never in git, stable across upgrades, one command |
| Images | **`scripts/build-images.sh` before `helm install`** (shared with k8s-up.sh) | Chart pulls from a registry | No registry locally; mirrors "push, then deploy" |

## Consequences
- ✅ `helm lint`, all 231 objects render; our 53 accepted by the live API server (dry run).
- ⚠️ The Helm install differs from k8s-up.sh in where Chaos Mesh/Strimzi run (documented in values.head.yaml).
- ⚠️ The live dev cluster still uses kustomize; the chart is verified on a fresh cluster (journal 037).
