#!/usr/bin/env bash
# Start the local development MongoDB (step 1.1). Safe to run repeatedly.
#   - data lives in the Docker volume "shop-mongo-data", so it survives container deletion
#   - attached to the "shop-net" network, so other containers can reach it as "shop-mongo"
#   - memory capped (768 MB container, 256 MB cache) to protect the Mac's RAM budget
# Usage:  ./scripts/dev-mongo.sh          (start)
#         ./scripts/dev-mongo.sh stop     (stop; data is kept)
set -euo pipefail

if [[ "${1:-}" == "stop" ]]; then
  docker stop shop-mongo >/dev/null && echo "shop-mongo stopped (data kept in volume shop-mongo-data)"
  exit 0
fi

docker network inspect shop-net >/dev/null 2>&1 || docker network create shop-net >/dev/null

if docker ps -a --format '{{.Names}}' | grep -qx shop-mongo; then
  docker start shop-mongo >/dev/null
else
  docker run -d --name shop-mongo --network shop-net -p 27017:27017 \
    -v shop-mongo-data:/data/db --memory 768m \
    mongo:8.0 --wiredTigerCacheSizeGB 0.25 >/dev/null
fi

for _ in $(seq 1 30); do
  if docker exec shop-mongo mongosh --quiet --eval 'db.runCommand({ping:1}).ok' 2>/dev/null | grep -q 1; then
    echo "shop-mongo is up on localhost:27017 (from containers on shop-net: shop-mongo:27017)"
    exit 0
  fi
  sleep 1
done
echo "shop-mongo did not respond within 30 s; check: docker logs shop-mongo" >&2
exit 1
