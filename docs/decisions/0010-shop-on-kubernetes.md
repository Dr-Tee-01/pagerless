# 0010 — How ShopVerse runs on Kubernetes

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Pagerless acts on Kubernetes, so ShopVerse must run there, with persistent databases, real passwords, settings outside the code, locked-down containers, and access from the Mac. Everything must be reproducible from nothing (for SRE-Bench).

## Decisions and options
| Topic | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Databases | **StatefulSets** (1 replica each) + PVCs on kind's `local-path` | Deployments with a shared volume; managed DB; operators (MongoDB/Redis operators) | Stable identity + own disk; operators hide too much for learning. Local-path pins data to one node, which we **accept** (and use as a failure scenario) |
| Passwords | **Secrets created by `scripts/k8s-secrets.sh`** (random, idempotent, never in git) | Secret YAML in git; Sealed Secrets / External Secrets / Vault | Simple and safe locally; a secret manager is the production upgrade |
| Settings | **ConfigMap `shop-config`** via `envFrom` | Hard-coded env per Deployment | One place for addresses and limits |
| Seeding | **Job** with retries (`--if-empty`) | initContainer in catalog | An initContainer would run in every replica (a race on a fresh DB) |
| Access from the Mac | **NodePort 30080 + kind `extraPortMappings` → 127.0.0.1:8007** | `kubectl port-forward` (pins to one pod, dies with the terminal); Ingress controller | Always-on, goes through the Service (real load balancing); Ingress later if needed |
| Packaging | **Kustomize** (`kubectl apply -k k8s/shop`) | Helm now | Built into kubectl; Helm in Phase 10 |
| Hardening | non-root 10001, read-only root FS, drop ALL caps, no privilege escalation, seccomp RuntimeDefault, `/tmp` emptyDir | defaults | Least privilege, verified with `touch /app/hack` |
| Replicas | 2 × catalog / cart / gateway | 1 each | Survive a pod or node loss; spread across both workers |
| Public images in kind | `docker save --platform` + `kind load image-archive` | pull from Docker Hub inside kind | Works offline-ish and avoids the multi-platform import error |

## Consequences
- ✅ `./scripts/k8s-up.sh` rebuilds everything from nothing in ~64 s.
- ✅ Databases require passwords (`requires authentication`, `NOAUTH` without them).
- ⚠️ Draining the node with `mongo-0`'s disk takes the catalog down (40 s of 503s in our test) until the node returns.
- ⚠️ Secrets are base64 in etcd; fine for a laptop.
- ⚠️ ConfigMap changes need `kubectl rollout restart`.
- ⚠️ Recreating the cluster loses all data (new passwords too). The script reseeds the catalog; carts start empty.
