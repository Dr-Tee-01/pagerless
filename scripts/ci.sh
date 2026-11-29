#!/usr/bin/env bash
# What CI runs (step 10.2), runnable on the Mac too: .github/workflows/ci.yml only calls this script.
#
#   ./scripts/ci.sh unit    every project's tests (MongoDB, Redis, Kafka from docker compose)
#   ./scripts/ci.sh chart   the Helm chart: up to date with k8s/ (build.py --check), lint, render
#   ./scripts/ci.sh e2e     mini-benchmark: fresh kind cluster → images → helm install → shop answers →
#                           one chaos scenario with its answer key; + one agent investigation if
#                           GEMINI_API_KEY is set (a repo secret; forks and keyless runs skip it)
#
# e2e makes its own kind cluster (CLUSTER, default pagerless-ci) with the usual host ports 8007-8009:
# on the Mac, stop the main cluster's nodes first (docker stop pagerless-control-plane pagerless-worker
# pagerless-worker2), and delete the CI cluster afterwards (kind delete cluster --name pagerless-ci).
set -Eeuo pipefail   # -E: the ERR trap also fires inside functions
cd "$(dirname "$0")/.."
step() { printf '\n==> %s\n' "$*"; }

unit() {
  step "test databases (docker compose: mongo, redis, kafka + topics)"
  docker compose up -d --wait mongo redis kafka
  docker compose run --rm kafka-init >/dev/null
  for d in pagerless chaos/runner services/*/; do
    [ -f "$d/pyproject.toml" ] && [ -d "$d/tests" ] || continue
    step "tests: $d"
    (cd "$d" && uv run --quiet pytest -q)
  done
}

chart() {
  step "chart is generated from k8s/ (no drift)"
  python3 charts/pagerless/build.py --check
  helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
  helm repo add grafana https://grafana.github.io/helm-charts >/dev/null 2>&1 || true
  helm repo add chaos-mesh https://charts.chaos-mesh.org >/dev/null 2>&1 || true
  helm repo add strimzi https://strimzi.io/charts/ >/dev/null 2>&1 || true
  helm dependency build charts/pagerless >/dev/null
  step "lint + render"
  helm lint charts/pagerless -n observability
  echo "rendered objects: $(helm template pagerless charts/pagerless -n observability | grep -c '^kind:')"
}

# When something in the cluster isn't ready: show which pods, why (events), and their last log lines.
diagnose() {
  step "DIAGNOSTICS: pods that are not ready"
  kubectl get pods -A -o wide | awk 'NR==1 {print; next} {split($3,r,"/")} $4 != "Completed" && (r[1] != r[2] || $4 != "Running")' || true
  for p in $(kubectl get pods -A --no-headers | awk '{split($3,r,"/")} $4 != "Completed" && (r[1] != r[2] || $4 != "Running") {print $1"/"$2}' | head -8); do
    step "describe + logs: $p"
    kubectl -n "${p%%/*}" describe pod "${p#*/}" | sed -n '/^Conditions:/,$p' | tail -25 || true
    kubectl -n "${p%%/*}" logs "${p#*/}" --all-containers --tail=30 2>&1 | tail -30 || true
    kubectl -n "${p%%/*}" logs "${p#*/}" --all-containers --previous --tail=15 2>/dev/null | tail -15 || true
  done
  step "node capacity"
  kubectl describe nodes | grep -A6 "Allocated resources" || true
}

e2e() {
  local cluster=${CLUSTER:-pagerless-ci}
  trap 'diagnose' ERR
  step "fresh kind cluster $cluster"
  kind get clusters 2>/dev/null | grep -qx "$cluster" || kind create cluster --name "$cluster" --config k8s/kind-cluster.yaml
  kubectl config use-context "kind-$cluster" >/dev/null
  step "images"
  CLUSTER="$cluster" ./scripts/build-images.sh
  chart
  step "helm install (everything: platform + Kafka + shop + agent identities + shoppers)"
  helm upgrade --install pagerless charts/pagerless -n observability --create-namespace --wait --timeout 25m
  kubectl -n kafka wait kafka/pagerless --for=condition=Ready --timeout=900s
  kubectl -n shop wait deploy --all --for=condition=Available --timeout=600s
  step "the shop answers"
  curl -fsS --retry 10 --retry-delay 6 --retry-all-errors http://localhost:8007/status
  echo
  step "one chaos scenario with its answer key (no LLM)"
  (cd chaos/runner && uv run --quiet python -m runner validate && uv run python -u -m runner run pod-kill-catalog)
  if [ -n "${GEMINI_API_KEY:-}" ]; then
    step "one agent investigation, graded (uses 1 run of the free LLM quota)"
    (cd chaos/runner && uv run python -u -m runner eval --runs 1 --seed 1)
  else
    echo "GEMINI_API_KEY not set: agent investigation skipped"
  fi
}

case "${1:-}" in
  unit|chart|e2e) "$1" ;;
  *) echo "usage: $0 unit|chart|e2e" >&2; exit 2 ;;
esac
