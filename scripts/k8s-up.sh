#!/usr/bin/env bash
# Bring up ShopVerse on the local kind cluster, from nothing if needed (step 1.5).
# Safe to run again at any time: every step skips what already exists.
#
#   1. create the kind cluster "pagerless" (if missing)          k8s/kind-cluster.yaml
#   2. build our images                                          docker compose build
#   3. load every image into the worker nodes                    (public ones via a single-platform archive)
#   4. create the database passwords (if missing)                scripts/k8s-secrets.sh
#   5. platform FIRST: Prometheus + Grafana, Loki + Alloy, Tempo, Chaos Mesh (Helm), PodMonitor + dashboard
#      + Kafka: Strimzi operator (Helm) + one KRaft node, demo topic, client pod   kubectl apply -k k8s/kafka
#   6. apply the shop and wait until everything is ready         kubectl apply -k k8s/shop
#      + the agent's read-only ServiceAccount + RBAC             kubectl apply -k k8s/pagerless
#   7. the fake shoppers                                         kubectl apply -k k8s/loadgen
#
# Usage:  ./scripts/k8s-up.sh            then open http://localhost:8007/status
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=pagerless
WORKERS=pagerless-worker,pagerless-worker2
KPS_VERSION=93.3.1   # kube-prometheus-stack chart, pinned (step 2.1)
LOKI_VERSION=7.6.0   # grafana/loki chart, pinned (step 2.2)
ALLOY_VERSION=1.16.0 # grafana/alloy chart, pinned (step 2.2)
TEMPO_VERSION=1.24.4 # grafana/tempo chart, pinned (step 2.3)
CHAOS_VERSION=2.8.8  # chaos-mesh chart, pinned (step 3.1)
STRIMZI_VERSION=1.3.1 # strimzi-kafka-operator chart, pinned (step 5.1; Kafka 4.3.1, KRaft only)
PLATFORM="linux/$(uname -m | sed -e 's/x86_64/amd64/' -e 's/aarch64/arm64/')"

step() { printf '\n==> %s\n' "$*"; }

# Full image name as the nodes store it: mongo:8.0 -> docker.io/library/mongo:8.0,
# pagerless/cart:0.1 -> docker.io/pagerless/cart:0.1
full_name() {
  local img=$1 first=${1%%/*}
  if [[ "$img" != */* ]]; then echo "docker.io/library/$img"
  elif [[ "$first" != *.* && "$first" != *:* && "$first" != localhost ]]; then echo "docker.io/$img"
  else echo "$img"; fi
}

# Is the image on EVERY worker node?
# (Not `crictl images -q <name>`: for a name it doesn't know, it ignores the filter and lists
#  every image, so that check always said "yes". `crictl inspecti` exits 1 when missing; journal 008.)
on_all_workers() {
  local ref; ref=$(full_name "$1")
  for node in ${WORKERS//,/ }; do
    docker exec "$node" crictl inspecti "$ref" >/dev/null 2>&1 || return 1
  done
}

step "1/7 cluster"
if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  echo "kind cluster '$CLUSTER' already exists"
else
  kind create cluster --config k8s/kind-cluster.yaml
fi

step "2/7 build images"
docker compose build --quiet
docker build --quiet -t pagerless/loadgen:0.3 services/loadgen >/dev/null   # fake shoppers (step 1.6)
# Bad releases of catalog for the bad-deploy scenarios (step 3.3): same code, one build-arg each.
# Neutral version numbers, so the tag doesn't reveal the bug (the runner's answer key does).
BAD_RELEASES="0.10.1:memory-leak 0.10.2:error-spike 0.10.3:crash-on-start"
for r in $BAD_RELEASES; do
  docker build --quiet --build-arg BUILD_VARIANT="${r#*:}" -t "pagerless/catalog:${r%%:*}" services/catalog >/dev/null
done
IMAGES=$(printf '%s\n' $(docker compose config --images | grep -v '^apache/kafka') pagerless/loadgen:0.3 \
  $(for r in $BAD_RELEASES; do echo "pagerless/catalog:${r%%:*}"; done) | sort -u)

step "3/7 load images into $WORKERS"
for img in $IMAGES; do
  if on_all_workers "$img"; then
    echo "  $img: already on the nodes"
    continue
  fi
  if [[ "$img" == pagerless/* ]]; then
    # our own images are single-platform, so they load directly
    kind load docker-image "$img" --name "$CLUSTER" --nodes "$WORKERS" >/dev/null
  else
    # public multi-platform images: `kind load docker-image` fails with "content digest ... not found"
    # (the Mac only has one platform's layers). Export just this platform, then load the archive.
    docker image inspect "$img" >/dev/null 2>&1 || docker pull --quiet "$img"
    archive="$(mktemp -t pagerless-image).tar"
    docker save --platform "$PLATFORM" "$img" -o "$archive"
    kind load image-archive "$archive" --name "$CLUSTER" --nodes "$WORKERS" >/dev/null
    rm -f -- "$archive"
  fi
  on_all_workers "$img" || { echo "  $img: STILL MISSING after loading" >&2; exit 1; }   # verify, don't assume
  echo "  $img: loaded"
done

step "4/7 secrets"
./scripts/k8s-secrets.sh

step "5/7 platform: Prometheus + Grafana, Loki + Alloy, Tempo, Chaos Mesh"
# BEFORE the shop: otherwise the apps start sending traces to a Tempo that doesn't exist yet,
# and the first minutes of spans are dropped (journal 012: 189 export errors until Tempo was ready).
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
helm repo add grafana https://grafana.github.io/helm-charts >/dev/null 2>&1 || true
helm repo add chaos-mesh https://charts.chaos-mesh.org >/dev/null 2>&1 || true
helm repo add strimzi https://strimzi.io/charts/ >/dev/null 2>&1 || true
# A failed refresh is not fatal: versions are pinned and usually cached (journal 011).
helm repo update prometheus-community grafana chaos-mesh strimzi >/dev/null 2>&1 || echo "warning: helm repo update failed; using the cached chart index"
helm upgrade --install kps prometheus-community/kube-prometheus-stack --version "$KPS_VERSION" \
  --namespace observability --create-namespace -f k8s/observability/values.yaml --wait --timeout 15m
# Logs (step 2.2): Loki stores and searches them, Alloy collects them from the pods.
helm upgrade --install loki grafana/loki --version "$LOKI_VERSION" \
  --namespace observability -f k8s/observability/loki-values.yaml --wait --timeout 10m
helm upgrade --install alloy grafana/alloy --version "$ALLOY_VERSION" \
  --namespace observability -f k8s/observability/alloy-values.yaml --wait --timeout 5m
# Traces (step 2.3): Tempo stores them; services send them via OTLP (OTEL_EXPORTER_OTLP_ENDPOINT in shop-config).
helm upgrade --install tempo grafana/tempo --version "$TEMPO_VERSION" \
  --namespace observability -f k8s/observability/tempo-values.yaml --wait --timeout 10m
# Chaos Mesh (step 3.1): injects failures; fenced to namespaces annotated chaos-mesh.org/inject=enabled (only shop).
helm upgrade --install chaos-mesh chaos-mesh/chaos-mesh --version "$CHAOS_VERSION" \
  --namespace chaos --create-namespace -f chaos/chaos-mesh-values.yaml --wait --timeout 10m
python3 k8s/observability/dashboards/build_shopverse.py >/dev/null   # regenerate dashboard JSON
kubectl apply -k k8s/observability                                  # PodMonitor + ShopVerse dashboard
# Kafka (step 5.1): the Strimzi operator watches only ns kafka; it turns k8s/kafka into a running Kafka.
kubectl create namespace kafka --dry-run=client -o yaml | kubectl apply -f -
helm upgrade --install strimzi strimzi/strimzi-kafka-operator --version "$STRIMZI_VERSION" \
  --namespace kafka -f k8s/kafka/strimzi-values.yaml --wait --timeout 5m
kubectl apply -k k8s/kafka
kubectl -n kafka wait kafka/pagerless --for=condition=Ready --timeout=600s

step "6/7 apply the shop"
# A Job's pod template can't be changed after creation ("The Job \"seed\" is invalid: spec.template"),
# so a new catalog image would make `apply` fail (journal 011). The seed is idempotent (--if-empty):
# delete the old Job and let apply create a fresh one.
kubectl -n shop delete job seed --ignore-not-found
kubectl apply -k k8s/shop
kubectl apply -k k8s/pagerless   # the agent's read-only identity (4.2) + the remediator's fenced write identity (8.1)
kubectl -n shop rollout status statefulset/mongo --timeout=300s
kubectl -n shop rollout status statefulset/redis --timeout=180s
kubectl -n shop wait job/seed --for=condition=complete --timeout=300s
for d in catalog cart gateway; do
  kubectl -n shop rollout status "deployment/$d" --timeout=300s
done


step "7/7 fake shoppers"
# Fake shoppers, day-shaped traffic (step 1.6). Pause them: kubectl -n loadgen scale deploy/loadgen --replicas=0
kubectl apply -k k8s/loadgen
kubectl -n loadgen rollout status deployment/loadgen --timeout=120s

printf '\nShopVerse:   http://localhost:8007/status\nGrafana:     http://localhost:8008/d/shopverse   (view without login)\nPrometheus:  http://localhost:8009\nShoppers:    kubectl -n loadgen logs deploy/loadgen --tail=-1 | grep summary\n'
curl -s localhost:8007/status; echo
