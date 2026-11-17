# 007 — the whole shop with one command (Docker Compose)

**Date:** 2026-11-17 · **Roadmap step:** 1.4 · **Branch:** `step/1.4-compose` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 1: build ShopVerse
   ✅ 1.1 catalog + MongoDB  ✅ 1.2 cart + Redis  ✅ 1.3 gateway
   ✅ 1.4 run it all together with ONE command (Docker Compose)   ← this entry
      1.5 move it to Kubernetes · 1.6 fake shoppers
```

## 🎯 Goal
Replace the helper scripts and long `docker run` lines with **one file** (`compose.yaml`) and **one command** that starts MongoDB, Redis, the seed job, catalog, cart and gateway **in the right order**. Then learn how Compose handles crashes, setting changes and data.

## 🧠 Concepts learned
- **Docker Compose:** services, service-name networking, `depends_on` + healthcheck conditions, one-off jobs, declarative updates, variable substitution, `down` vs `down -v` → [concepts/09-docker-compose.md](../concepts/09-docker-compose.md)
- **Idempotent init jobs** (`seed --if-empty`)
- **Restart policies:** restart on a crash, but respect a deliberate stop
- **PID 1 signal protection** inside containers
- **Binding to 127.0.0.1** to keep dev databases off the network

## 🛠 What we built / changed
| File | What it does |
|---|---|
| `compose.yaml` | The whole shop: mongo, redis, seed (job), catalog, cart, gateway; healthchecks, start order, memory limits, restart policy, volumes reusing `shop-mongo-data` / `shop-redis-data` |
| `services/catalog/app/seed.py` | New `--if-empty` flag: skip seeding when products exist (still ensures indexes) |
| `scripts/dev-mongo.sh`, `scripts/dev-redis.sh` | **Deleted** (replaced by Compose; they'd conflict on ports) |
| Test conftests, `services/README.md`, `docs/CHEATSHEET.md`, `docs/TROUBLESHOOTING.md`, `CLAUDE.md` | Now say `docker compose up -d mongo redis` instead of the scripts |

## ⌨️ Every command, what it did, what it showed

### Setup
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/1.4-compose` | Branch | |
| 2 | `docker ps -a`, `docker volume ls`, `docker compose version` | Looked at what's running | `shop-mongo`, `shop-redis` (ours); **`orderbook-postgres`, `orderbook-pgadmin` (another project: not touched)**; Compose **5.5.0** |
| 3 | `mongosh … countDocuments()`, `redis-cli --scan 'cart:*:qty'` | Recorded the data before migrating | 5,000 products; carts `priya`, `tirth` |
| 4 | `docker rm -f shop-mongo shop-redis` + `docker network rm shop-net` | Retired the hand-started containers | Volumes `shop-mongo-data`, `shop-redis-data` **kept** |
| 5 | Edited `seed.py` (`--if-empty`) + wrote `compose.yaml` | | |
| 6 | `docker compose config --quiet` / `--services` | Validated the file | Valid; `redis mongo seed catalog cart gateway` |

### Start everything
| # | Command | What it did | Result |
|---|---|---|---|
| 7 | `docker compose up -d --build` | Built 3 images, started all services in healthcheck order | **exit 0 in 24 s** |
| 8 | `docker inspect … .State.StartedAt` (sorted) | Checked the actual start order | redis + mongo 09:41:55 → seed :01.1 (exited 0) → catalog :01.7 → cart :07.3 → gateway :12.9 ✅ |
| 9 | `docker compose ps -a` | Status | 5 × **healthy**; seed `Exited (0)`; only gateway on `0.0.0.0:8006`; mongo/redis on `127.0.0.1` |
| 10 | `docker compose logs seed` | What the seed job did | `already has 5000 products: skipping seed (--if-empty)` |
| 11 | `docker stats --no-stream` | Memory | cart 46, catalog 43, gateway 48, mongo 104, redis 6 MiB ≈ **250 MB** total |
| 12 | `curl localhost:8006/api/cart -H 'X-User-Id: priya'` | Did old data carry over? | **priya's cart from step 1.3: 2 items, 19,654.00** ✅ |
| 13 | Search "lamp" → add 2 → view cart (user `compose-demo`) | Shopping through the front door | Hanging Lamp; 2 items, 3,956.00; `/status` all ready |
| 14 | `uv run pytest -q` in hello, catalog, cart, gateway | All tests vs Compose's databases | **5 + 11 + 15 + 15 = 46 passed** |

### Breaking it
| # | Command | What it did | Result |
|---|---|---|---|
| 15 | `docker kill shopverse-catalog-1` | 💥 Kill from **outside** | `exited`, exit **137**, **restarts=0**: not restarted (Docker treats kill as a deliberate stop) |
| 16 | `docker compose start catalog` | 🔧 Start it | healthy again |
| 17 | `docker compose exec catalog python -c "os.kill(1, signal.SIGKILL)"` | 💥 SIGKILL to PID 1 from **inside** | **Nothing happened** (running, restarts=0): the kernel ignores signals to PID 1 from inside its namespace unless handled, and SIGKILL can't be handled |
| 18 | `… os.kill(1, signal.SIGTERM)` | 💥 The process exits **on its own** | **restarts=1** within 2 s, healthy 5 s later; logs: `Shutting down` → `Finished server process [1]` → `Started server process [1]` |
| 19 | `docker compose up -d` (nothing changed) | Declarative check | **Same container IDs**: nothing restarted; only the seed job re-ran (it runs on every `up`) |
| 20 | `RATE_LIMIT_CAPACITY=3 RATE_LIMIT_REFILL_PER_SEC=0.5 docker compose up -d` | Changed one setting | **Only gateway recreated** (`8403f5` → `79109f`); 5 quick requests → `200 200 200 429 429` |
| 21 | `docker compose up -d` (defaults again) | Revert | gateway recreated; `x-ratelimit-limit: 20` |
| 22 | `docker compose down` → `docker compose up -d` | 💥 Remove all containers + network, keep volumes | Removed in reverse order (gateway first). Back in **18 s**: **5,000 products, priya's 2 items** ✅ |
| 23 | `docker compose down -v` → `docker compose up -d` | 💥 Also **delete the volumes** | Back in **18 s**: seed `inserted 5000 products`, indexes `_id_, category_price, text_search`; priya's cart **gone** (expected) |

### Clean-up
| # | Command | What it did | Result |
|---|---|---|---|
| 24 | `sed`/`python` edits + `git rm scripts/dev-mongo.sh scripts/dev-redis.sh` | Pointed current docs and tests at Compose; removed the old scripts | Journal entries left unchanged (history) |
| 25 | `uv run pytest -q` (catalog, cart, gateway) | Re-verified | 11 + 15 + 15 passed |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| Containers started strictly in dependency order | `condition: service_healthy` / `service_completed_successfully` work: no "database not ready" races |
| Seed skipped when data existed, filled it when empty | An **idempotent** init job, safe on every start |
| Same container IDs after an unchanged `up`; only the gateway recreated after one env change | Compose is **declarative**: it changes only the difference |
| `docker kill` → not restarted; process exit → restarted | `unless-stopped` respects deliberate stops |
| `kill -9 1` inside the container did nothing | PID 1 signal protection |
| `down` kept data, `down -v` gave a fresh seeded shop in 18 s | Data lives in volumes; a known starting state is one command away |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| zsh: `no matches found: --include=*.py` (my grep) | zsh treats unquoted `*` as a glob | Quote patterns: `--include='*.py'` |
| `kill -9 1` inside a container didn't stop the app | PID 1 ignores unhandled signals from inside its namespace | Use SIGTERM (handled), or `docker kill` / `docker compose kill` from outside |
| (avoided) old scripts would grab ports 27017/6379 and clash with Compose | Two ways to start the same thing | Deleted the scripts; Compose is the only way |

## 🤔 Decisions made
- Docker Compose for the local stack, healthcheck-ordered, only the gateway public, databases on `127.0.0.1` → [ADR-0009](../decisions/0009-docker-compose-for-local-stack.md)
- Catalog image bumped to **0.2** (seed `--if-empty`)
- `restart: unless-stopped` and `mem_limit` on every long-running service

## ✅ Check your understanding
1. Why did catalog wait for the seed job to *finish*, not just start?
2. You run `docker compose up -d` twice in a row with no changes. What restarts?
3. What's the difference between `down` and `down -v`, and when would you use each?
4. Why did `docker kill` leave catalog dead, while the SIGTERM test got it restarted?

<details><summary>Answers</summary>

1. `condition: service_completed_successfully`: catalog should only start serving once the products exist. Starting earlier could show an empty catalog, or race with the seed's `drop()` on a fresh database.
2. No long-running container: the IDs stay the same. Only the one-off **seed** job runs again, and `--if-empty` makes that harmless.
3. `down` removes containers and the network but **keeps the volumes** (data): use it for a normal stop. `down -v` also **deletes the volumes**: use it when you want a clean slate (e.g. before a benchmark run).
4. `restart: unless-stopped` restarts containers whose process **exits on its own** (a crash, or here a SIGTERM shutdown), but respects a **deliberate** stop from the Docker side (`docker stop` / `docker kill`).
</details>

## 💼 Interview talking points
- "One `docker compose up` brings the whole stack up in dependency order using healthcheck conditions, including a one-off, idempotent seed job that catalog waits on."
- "Only the gateway is published; databases bind to 127.0.0.1 for local tests; internal services have no ports at all."
- "`down -v` plus `up` gives a fresh, seeded environment in about 18 seconds. That's the reset button for my failure-injection benchmark."
- "I verified restart semantics empirically: processes that exit get restarted, deliberate `docker kill` is respected, and SIGKILL to PID 1 from inside a container is ignored by the kernel."

## ❓ Open questions / revisit later
- Databases still have no authentication (Kubernetes Secrets in step 1.5).
- Scaling a service (`--scale catalog=3`) and how cart's connection pooling spreads load: try it in Kubernetes instead.
- A hung Redis (`docker compose pause redis`) and its cost to the gateway (from journal 006).

## ⏭ Next step
**1.5 Move to Kubernetes:** the same shop on the kind cluster: Deployments, Services, StatefulSets for the databases, ConfigMaps and Secrets (with database passwords), probes, resource limits.
