#!/usr/bin/env bash
# Build every Pagerless image and load it into a kind cluster's worker nodes (steps 1.5, 3.3; 10.1).
# Used by k8s-up.sh and before `helm install` (Helm installs what runs; it can't build or load images,
# the same way a real project pushes images to a registry before deploying).
#
#   1. build our images                       docker compose build + loadgen + the 3 bad catalog releases
#   2. load every image into the workers      (public ones via a single-platform archive)
#
# Usage:  ./scripts/build-images.sh                         (cluster "pagerless")
#         CLUSTER=pagerless-helm ./scripts/build-images.sh   (another kind cluster; workers <name>-worker, -worker2)
# Safe to run again: images already on every worker are skipped.
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=${CLUSTER:-pagerless}
WORKERS=${WORKERS:-$CLUSTER-worker,$CLUSTER-worker2}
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

step "build images"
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

step "load images into $WORKERS"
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
    archive="$(mktemp "${TMPDIR:-/tmp}/pagerless-image.XXXXXX").tar"   # portable: GNU mktemp needs X's
    docker save --platform "$PLATFORM" "$img" -o "$archive"
    kind load image-archive "$archive" --name "$CLUSTER" --nodes "$WORKERS" >/dev/null
    rm -f -- "$archive"
  fi
  on_all_workers "$img" || { echo "  $img: STILL MISSING after loading" >&2; exit 1; }   # verify, don't assume
  echo "  $img: loaded"
done
