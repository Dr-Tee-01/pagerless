# 0019 — Agent tools: a read-only ServiceAccount, five fixed tools, guards for what RBAC can't see

**Date:** 2026-11-17 · **Status:** Accepted

## Context
The investigating agent needs evidence (pods, releases, events, metrics, logs) but must not change the cluster (Phase 8 adds remediation with guardrails) and must never see the benchmark's answer key: Chaos Mesh objects, `sre_bench`, Secrets, or `pods/exec` (which shows `BUILD_VARIANT`, ADR-0017).

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Identity | **ServiceAccount `pagerless/pagerless-agent`, token from `kubectl create token` (1 h)** | The admin kubeconfig; impersonation (`--as`) | Admin = no RBAC; `--as` still needs admin rights. A real token makes the API server enforce the rules |
| Permissions | **ClusterRole read-only (pods, pods/log, events, services, endpoints, configmaps, deployments, replicasets, statefulsets, jobs) bound in `shop` only; nodes cluster-wide** | `view` ClusterRole; cluster-wide read | `view` covers every namespace; we need only `shop` |
| API access | **Direct REST (httpx2) to the API server** | `kubectl` subprocess; the `kubernetes` Python client | Shows exactly what's sent; one dependency; same code in-cluster |
| Tools | **5 fixed tools: `get_pods`, `get_deploy_history`, `get_events`, `query_metrics`, `search_logs`** | A generic kubectl/PromQL/LogQL passthrough | Every guard lives in the tools; a generic tool bypasses them |
| What RBAC can't see | **Events: field selector + client filter on `chaos-mesh.org`. Metrics: refuse "chaos" queries, drop series from other namespaces or with chaos label values. Logs: always `namespace="shop"`** | Trust RBAC | Found live: 5/11 events were Chaos Mesh's; chaos-daemon pods appeared in `max by (pod)` results |
| Result size | **Summaries; cap 6,000 chars by halving the longest list (JSON stays valid)** | Raw objects; text truncation | Results are re-sent every call; truncated JSON is unusable |

## Decision
`k8s/pagerless/` (namespace + RBAC, applied by `k8s-up.sh`); `pagerless/src/pagerless/tools/` (`kube.py`, `k8s.py`, `observe.py`, `registry.py`, CLI `python -m pagerless.tools`).

## Consequences
- ✅ The API server, not our code, refuses Secrets, exec, writes, chaos objects and other namespaces (verified with `auth can-i` and live 403 tests).
- ✅ Tools are individually testable, offline and live.
- ⚠️ Residual leak: a PromQL aggregate with no labels at all (`sum(container_cpu…)`) still includes chaos pods' numbers. Fix later with a label-enforcing proxy (prom-label-proxy) if it matters.
- ⚠️ Prometheus/Grafana/Loki are reached without authentication (anonymous Grafana viewer): fine in kind, not in production.
- ⚠️ ConfigMaps are readable: never put secrets in them (rule already in place).
- ⚠️ Any new tool must be reviewed against the answer-key leak list (concept 19).
