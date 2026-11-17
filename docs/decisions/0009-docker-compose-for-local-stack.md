# 0009 — Run the local shop with Docker Compose

**Date:** 2026-11-17 · **Status:** Accepted (replaces `scripts/dev-mongo.sh` and `scripts/dev-redis.sh`)

## Context
Starting ShopVerse took two helper scripts and three long `docker run` commands in a precise order, with hand-made network names. It was error-prone, impossible to remember, and too slow for the hundreds of resets SRE-Bench will need.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| Keep scripts + `docker run` | Nothing new | Order and wiring by hand; drifts; a script per service |
| **Docker Compose** | One declarative file; dependency order via healthchecks; one command up/down; standard tool | Single machine only |
| Go straight to Kubernetes | Production-like | Slower inner loop for development and tests; that's step 1.5 anyway |

## Decision
`compose.yaml` at the repo root, project `shopverse`:
- **mongo**, **redis** (same settings as the old scripts), **seed** (one-off, `--if-empty`), **catalog**, **cart**, **gateway**.
- Start order enforced with `condition: service_healthy` / `service_completed_successfully`; catalog and cart healthchecks use `/ready`.
- **Only the gateway is public** (`8006`); mongo and redis are published on **`127.0.0.1` only**, so the service tests on the Mac can reach them.
- Named volumes **reuse** `shop-mongo-data` / `shop-redis-data`, so existing data carried over.
- `restart: unless-stopped`, `mem_limit` per service; rate limits overridable via `${VAR:-default}`.
- The old `scripts/dev-*.sh` are **deleted**: they bound the same ports and would conflict.

## Consequences
- ✅ `docker compose up -d --build` → whole shop healthy in ~24 s (first build) / ~18 s (after).
- ✅ `down -v` + `up` → a fresh, seeded shop: reproducible starting state for experiments.
- ✅ All 46 service tests run against Compose's databases.
- ⚠️ The catalog image is now `0.2` (seed `--if-empty`); cart and gateway stay `0.1`.
- ⚠️ The databases still have no authentication (fine on `127.0.0.1`; fixed in Kubernetes, step 1.5).
