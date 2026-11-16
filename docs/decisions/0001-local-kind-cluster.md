# 0001 — Run Kubernetes locally with kind

**Date:** 2026-11-16 · **Status:** Accepted

## Context
Pagerless needs a real Kubernetes cluster that we can break on purpose, over and over, at no cost. Some failure scenarios (node disk pressure, draining a node) need **more than one node**.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| **kind** (Kubernetes in Docker) | Free; multi-node clusters; the standard for CI testing; create/destroy in ~1 min | Not identical to cloud networking/storage |
| k3d (k3s in Docker) | Lighter on RAM; multi-node | k3s differs slightly from upstream Kubernetes |
| OrbStack's built-in Kubernetes | Zero setup | Single node only — can't do node-level scenarios |
| Minikube | Popular, many add-ons | Heavier; multi-node is clunkier |
| Cloud (EKS/GKE/AKS) | Real production environment | Costs money; slow to create/destroy |

## Decision
**kind**, with **1 control-plane + 2 worker nodes**.

## Consequences
- ✅ Free, fast to reset when we break something badly (`kind delete cluster && kind create cluster`).
- ✅ The same tool runs in GitHub Actions CI later (Phase 10).
- ⚠️ Shares your Mac's 16 GB RAM — must keep retention and replica counts low (see the machine budget in the roadmap).
- ⚠️ Cloud-only features (cloud load balancers, managed disks) won't be exercised. Acceptable for this project.
