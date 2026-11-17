# 09 — Docker Compose: the whole app in one file

## In one sentence
**Docker Compose** describes a multi-container app (services, images, settings, networks, volumes, start-up order) in one YAML file, so `docker compose up` starts all of it and `docker compose down` removes it.

## Analogy: the written recipe for the whole meal
Before Compose we cooked each dish from memory: two scripts, three long `docker run` lines, the right order, the right network names. `compose.yaml` is the **written recipe**: which dishes (services), which pans (images), what order (`depends_on`), and "don't serve the main course until the starter is ready" (healthchecks). Anyone can follow it and get the same dinner.

## How it works

### The file (`compose.yaml`)
```yaml
name: shopverse                 # project name: containers become shopverse-<service>-1
services:
  catalog:
    build: ./services/catalog   # build from this folder's Dockerfile...
    image: pagerless/catalog:0.2   # ...and tag the result
    environment: {MONGO_URL: mongodb://mongo:27017}
    depends_on:
      mongo: {condition: service_healthy}
      seed:  {condition: service_completed_successfully}
    healthcheck: {test: [...], interval: 5s}
    mem_limit: 256m
    restart: unless-stopped
volumes:
  mongo-data: {name: shop-mongo-data}
```

### Networking: by service name
Compose creates one private network per project (`shopverse_default`). Every service is reachable **by its service name**: `mongodb://mongo:27017`, `http://catalog:8000`. No `--network` flags, no IP addresses.

### Start-up order with healthchecks
`depends_on` alone only waits for a container to **start**, not to be **ready**. Adding `condition` fixes that:
| Condition | Waits until |
|---|---|
| `service_started` (default) | The container has started (the app may not be listening yet!) |
| `service_healthy` | Its **healthcheck** passes |
| `service_completed_successfully` | A one-off job has **exited with code 0** |

Our chain: `mongo (healthy) → seed (exited 0) → catalog (healthy) → cart (healthy, also needs redis) → gateway`. We measured it: 09:41:55 → :01 → :01.7 → :07 → :12.

For catalog and cart the compose healthcheck calls **`/ready`** (can it serve?), so dependents wait until it can actually serve. A Compose healthcheck plays the role of both of Kubernetes' probes, so it should answer "is it usable?".

### One-off jobs
`seed` runs, fills the catalog **only if it's empty** (`--if-empty`), and exits. It runs on **every** `up`, so it must be **idempotent**: running it twice must be as safe as running it once.

### Declarative updates
`docker compose up -d` compares the file with what's running and changes **only the differences**:
- nothing changed → nothing restarted (same container IDs);
- one environment variable changed → only that service is **recreated**;
- code changed + `--build` → only the rebuilt services are recreated.
Variable substitution: `${RATE_LIMIT_CAPACITY:-20}` comes from your shell or `.env`, defaulting to 20.

### Lifecycle
| Command | Containers | Network | Volumes (data) |
|---|---|---|---|
| `docker compose stop` | stopped (kept) | kept | kept |
| `docker compose down` | **removed** | removed | **kept** |
| `docker compose down -v` | removed | removed | **deleted** |
`down` removes in **reverse dependency order** (gateway first, databases last).

### Restart policies
`restart: unless-stopped` restarts a container whose process exits **on its own**, but **not** one you stopped deliberately (`docker stop` / `docker kill`). We saw both: SIGTERM from inside → restarted within ~2 s (`RestartCount=1`); `docker kill` → stayed exited (137).

### PID 1 and signals (a surprise we hit)
The app is **PID 1** inside its container. The kernel won't deliver signals to PID 1 from inside its own container unless the process installed a handler for them. **SIGKILL can't be handled, so `kill -9 1` from inside does nothing.** SIGTERM works because uvicorn handles it. (`docker kill` works because it signals from *outside* the container.)

### Ports and exposure
- `"8006:8000"`: the gateway is public (all network interfaces).
- `"127.0.0.1:27017:27017"`: Mongo is reachable **only from this Mac** (for the tests), not from your Wi-Fi network.
- catalog and cart: **no ports**, internal only.

## How Pagerless uses it
- **Reset to a known state in ~18 s** (`down -v` + `up`): the foundation of reproducible failure experiments in SRE-Bench.
- A quick local stack while building detectors and the agent, before running everything on Kubernetes.
- Healthchecks and restart counts are signals the agent will read (in Kubernetes: probes and `restartCount`).

## Common mistakes
- **`depends_on` without `condition: service_healthy`:** the app starts before the database is ready.
- **Non-idempotent init jobs** (our original seed dropped the collection every time).
- **Publishing database ports on `0.0.0.0`:** anyone on your network can reach an unauthenticated database.
- **`down -v` by accident:** deletes the data.
- **Expecting restart policies to undo `docker stop`/`kill`:** they don't.
- **Hard-coding `container_name`:** stops you scaling a service.

## Interview questions
1. What does `depends_on` guarantee by default, and how do you make a service wait until another is actually ready?
2. What's the difference between `docker compose down` and `down -v`?
3. You change one environment variable and run `docker compose up -d`. What happens?
4. Why must an init/seed job be idempotent?
5. Why didn't `kill -9 1` inside the container stop the app?
6. When is Compose enough, and when do you need Kubernetes?

<details><summary>Answers</summary>

1. Only start **order**: the dependency's container has started, not that the app is ready. Use a `healthcheck` on the dependency and `depends_on: {x: {condition: service_healthy}}` (or `service_completed_successfully` for jobs).
2. `down` removes containers and networks but keeps named volumes (data). `down -v` also deletes the volumes, giving a fresh start.
3. Compose sees that only that service's configuration differs and **recreates only that service**; everything else keeps running with the same container IDs.
4. Because it runs on every `up` (and after restarts). A non-idempotent job (e.g. drop + insert) would wipe or duplicate data each time.
5. Inside a PID namespace, the kernel only delivers signals to PID 1 that it has a handler for, and SIGKILL can never have one, so it's ignored. Signals from outside the container (`docker kill`) do work.
6. Compose: one machine, development, small deployments, quick reproducible stacks. Kubernetes: many machines, self-healing across nodes, rolling updates and rollbacks, autoscaling, fine-grained RBAC, and a standard production API.
</details>
