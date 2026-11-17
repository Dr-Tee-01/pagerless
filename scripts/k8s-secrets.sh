#!/usr/bin/env bash
# Create the shop's database passwords as Kubernetes Secrets (step 1.5).
#   - random 48-character hex passwords (URL-safe: they go inside connection strings)
#   - created ONLY if missing, so running this again never changes existing passwords
#   - the values are never printed and never written to a file in the repo
# Usage:  ./scripts/k8s-secrets.sh
set -euo pipefail

NS=shop
# "create --dry-run | apply" = create it the declarative way, so a later `kubectl apply -k k8s/shop`
# doesn't warn about a missing last-applied-configuration annotation (journal 008).
kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f - >/dev/null

create_if_missing() {
  local name=$1; shift
  if kubectl -n "$NS" get secret "$name" >/dev/null 2>&1; then
    echo "secret/$name already exists (unchanged)"
  else
    kubectl -n "$NS" create secret generic "$name" "$@" >/dev/null
    echo "secret/$name created"
  fi
}

create_if_missing mongo-credentials \
  --from-literal=username=shop-admin \
  --from-literal=password="$(openssl rand -hex 24)"

create_if_missing redis-credentials \
  --from-literal=password="$(openssl rand -hex 24)"

# Grafana admin login (step 2.1), in the observability namespace.
# Read it when needed:  kubectl -n observability get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d
NS=observability
kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
create_if_missing grafana-admin \
  --from-literal=admin-user=admin \
  --from-literal=admin-password="$(openssl rand -hex 16)"
