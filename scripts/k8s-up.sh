#!/usr/bin/env bash
# Bring up ShopVerse on the local kind cluster, from nothing if needed (step 1.5).
# Safe to run again at any time: every step skips what already exists.
#
#   1. create the kind cluster "pagerless" (if missing)          k8s/kind-cluster.yaml
#   2. build our images                                          docker compose build
#   3. load every image into the worker nodes                    (public ones via a single-platform archive)
#   4. create the database passwords (if missing)                scripts/k8s-secrets.sh
#   5. apply the shop and wait until everything is ready         kubectl apply -k k8s/shop
#      + the fake shoppers                                       kubectl apply -k k8s/loadgen
#
# Usage:  ./scripts/k8s-up.sh            then open http://localhost:8007/status
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=pagerless
WORKERS=pagerless-worker,pagerless-worker2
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

step "1/5 cluster"
if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  echo "kind cluster '$CLUSTER' already exists"
else
  kind create cluster --config k8s/kind-cluster.yaml
fi

step "2/5 build images"
docker compose build --quiet
docker build --quiet -t pagerless/loadgen:0.1 services/loadgen >/dev/null   # fake shoppers (step 1.6)
IMAGES=$(printf '%s\n' $(docker compose config --images) pagerless/loadgen:0.1 | sort -u)

step "3/5 load images into $WORKERS"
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

step "4/5 secrets"
./scripts/k8s-secrets.sh

step "5/5 apply the shop"
kubectl apply -k k8s/shop
kubectl -n shop rollout status statefulset/mongo --timeout=300s
kubectl -n shop rollout status statefulset/redis --timeout=180s
kubectl -n shop wait job/seed --for=condition=complete --timeout=300s
for d in catalog cart gateway; do
  kubectl -n shop rollout status "deployment/$d" --timeout=300s
done

# Fake shoppers, day-shaped traffic (step 1.6). Pause them: kubectl -n loadgen scale deploy/loadgen --replicas=0
kubectl apply -k k8s/loadgen
kubectl -n loadgen rollout status deployment/loadgen --timeout=120s

printf '\nShopVerse is up:  http://localhost:8007/status   (shoppers: kubectl -n loadgen logs deploy/loadgen --tail=-1 | grep summary)\n'
curl -s localhost:8007/status; echo
