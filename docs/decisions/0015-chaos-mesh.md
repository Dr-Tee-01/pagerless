# 0015 — Inject failures with Chaos Mesh, fenced to the shop namespace

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Pagerless needs failures that are **precise** (delay one service's network, cut one link), **reproducible**, **time-boxed**, and **safe** (they must never hit the monitoring that measures them). Our Phase 1–2 methods (`kubectl scale 0`, `kill -STOP`, `docker stop`) could only switch whole things off.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| **Chaos Mesh** (CNCF) | Kubernetes-native CRDs; pod/network/stress/IO/time/DNS/HTTP faults; auto-recovery by duration; namespace filter; scheduling and workflows | Privileged daemon on each node; another component |
| LitmusChaos | CNCF, large experiment hub | Heavier (portal, more components) |
| Hand-rolled (`kubectl`, `tc` via exec) | No new component | Not reproducible, no auto-recovery; `tc` needs privileges our hardened pods don't have |
| Toxiproxy | Great for network faults | Needs a proxy inserted into every connection path |

## Decision
- Chaos Mesh **2.8.8** (Helm, namespace `chaos`), `chaosDaemon.runtime: containerd` + `socketPath: /run/containerd/containerd.sock`, 1 controller replica, **no dashboard**.
- **`enableFilterNamespace: true`**; only `shop` carries `chaos-mesh.org/inject: enabled` (declared in `k8s/shop/namespace.yaml`).
- Experiments are YAML in `chaos/experiments/` (pod-kill, delay, partition, CPU stress, plus a fence test).
- `chaos/observe.py` summarises peak vs baseline of key Prometheus signals for any time window.
- Installed by `scripts/k8s-up.sh` with the rest of the platform (before the shop).

## Consequences
- ✅ Four distinct, reproducible failure fingerprints; the fence verified (Grafana experiment: `Selected=False`).
- ✅ Found and fixed a real bug (cart's Redis retry budget > the gateway's timeout) → cart 0.7 + a budget test.
- ⚠️ chaos-daemon is privileged on every node: acceptable on a local cluster; in production restrict it to non-critical nodes and namespaces.
- ⚠️ Back-to-back experiments pollute each other's baselines: the scenario runner (3.2) must enforce a cool-down.
- ⚠️ Experiments aren't yet visible as dashboard annotations (open question).
