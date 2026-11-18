# Redis (carts, rate limits)

## Who uses it
cart stores carts in Redis db 0; the gateway keeps rate-limit buckets in db 1. Redis runs as StatefulSet redis (one pod, data on a PVC). Clients retry twice with backoff, so one blip is invisible; a sustained problem shows as cart 503 "cart storage unavailable" and gateway "rate limiter unavailable".

## Reading the error text
"Connection refused" = the address exists but nothing listens (Redis process down or restarting). "Name or service not known" = the name doesn't resolve (the pod is gone; its headless Service has no record). "Timeout connecting" / "Timeout reading" = packets don't arrive: the network path is slow or cut, or Redis is overloaded.

## Is Redis itself healthy?
Check the redis-0 pod (Running, ready, restarts), its CPU/memory, and its own logs. If Redis is healthy but cart can't reach it, the problem is the path between them (network), not Redis.
