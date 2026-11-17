#!/usr/bin/env bash
# Start the local development Redis (step 1.2). Safe to run repeatedly.
#   --appendonly yes          : log every write to disk (AOF), so data survives a restart
#   --maxmemory 64mb          : hard memory ceiling (protects the Mac's RAM budget)
#   --maxmemory-policy volatile-lru : when full, evict least-recently-used keys THAT HAVE A TTL
#                               (every cart has one, so old abandoned carts go first)
#   volume shop-redis-data    : the AOF file lives outside the container
#   network shop-net          : other containers reach it as "shop-redis"
# Usage:  ./scripts/dev-redis.sh          (start)
#         ./scripts/dev-redis.sh stop     (stop; data kept)
set -euo pipefail

if [[ "${1:-}" == "stop" ]]; then
  docker stop shop-redis >/dev/null && echo "shop-redis stopped (data kept in volume shop-redis-data)"
  exit 0
fi

docker network inspect shop-net >/dev/null 2>&1 || docker network create shop-net >/dev/null

if docker ps -a --format '{{.Names}}' | grep -qx shop-redis; then
  docker start shop-redis >/dev/null
else
  docker run -d --name shop-redis --network shop-net -p 6379:6379 \
    -v shop-redis-data:/data --memory 128m \
    redis:8.0-alpine redis-server \
      --appendonly yes --maxmemory 64mb --maxmemory-policy volatile-lru >/dev/null
fi

for _ in $(seq 1 20); do
  if [[ "$(docker exec shop-redis redis-cli ping 2>/dev/null)" == "PONG" ]]; then
    echo "shop-redis is up on localhost:6379 (from containers on shop-net: shop-redis:6379)"
    exit 0
  fi
  sleep 0.5
done
echo "shop-redis did not respond; check: docker logs shop-redis" >&2
exit 1
