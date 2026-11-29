# 002 — Docker fundamentals

**Date:** 2026-11-16 · **Roadmap step:** 0.2 · **Branch:** `step/0.2-docker` · **Time spent:** ~1h (6 min of it waiting for the first image download)

## 🎯 Goal
Build a tiny FastAPI service, run it on the Mac, package it as a **multi-stage, non-root Docker image**, run it as a container, and learn images, layers, the build cache, ports and env vars, including by breaking things.

## 🧠 Concepts learned
- **Images, layers, build cache, multi-stage builds, ports, env vars, non-root** → [concepts/04-docker-images-and-dockerfiles.md](../concepts/04-docker-images-and-dockerfiles.md)
- **Git: staging, commits, amend, branches** (from finishing step 0.1) → [concepts/03-git-basics.md](../concepts/03-git-basics.md)
- **uv projects:** `pyproject.toml` (what we depend on), `uv.lock` (exact pinned versions), `.venv/` (isolated environment), dev dependency groups
- **FastAPI basics:** a function + a decorator (`@app.get("/health")`) = an HTTP endpoint that returns JSON
- **Exit code 137** = 128 + 9 (signal 9, SIGKILL). The same code appears when Kubernetes kills a container for using too much memory (`OOMKilled`)

## 🛠 What we built
| File | What it does |
|---|---|
| `services/hello/pyproject.toml` | Project definition: depends on `fastapi`, `uvicorn[standard]`; dev group `pytest`, `httpx` |
| `services/hello/uv.lock` | Exact versions of every package, so builds are reproducible |
| `services/hello/app/main.py` | `GET /` (message + hostname + `GREETING` env var), `GET /health` |
| `services/hello/tests/test_main.py` | 3 tests using FastAPI's `TestClient` (no server needed) |
| `services/hello/Dockerfile` | Multi-stage build: `builder` (uv installs deps) → `runtime` (venv + code, non-root user, HEALTHCHECK) |
| `services/hello/.dockerignore` | Keeps `.venv/`, caches, tests and `.env` out of the build |

## ⌨️ Commands run (in order)
```bash
# --- git (finishing 0.1) ---
git init -b main                                 # new repo in the permanent folder (.git wasn't copied)
git add . && git commit -m "Step 0.1: ..."      # first commit (1592576)
git config --global user.name / user.email       # real identity
git commit --amend --reset-author --no-edit      # rewrite commit with new identity → new ID c3715b7
git switch -c step/0.2-docker                    # branch for this step

# --- the service, without Docker ---
cd services/hello
uv init --bare --name hello                      # just a pyproject.toml
uv add fastapi "uvicorn[standard]"               # runtime dependencies → pyproject + uv.lock + .venv
uv add --dev pytest httpx                        # test-only dependencies
uv run pytest -q                                 # 3 passed
uv run uvicorn app.main:app --port 8000          # run the server on the Mac
curl -s localhost:8000/health                    # {"status":"ok"}

# --- Docker ---
docker build --progress=plain -t pagerless/hello:0.1 .   # first build: ~6 min (download), deps 2.4 s
docker images pagerless/hello                    # 258 MB
docker history pagerless/hello:0.1               # the layers and their sizes
docker run -d --name hello -p 8080:8000 -e GREETING=namaste pagerless/hello:0.1
curl -s localhost:8080/                          # hostname = container ID, greeting = namaste
docker ps                                        # Up … (healthy)
docker exec hello sh -c 'whoami; python --version; command -v uv'   # appuser, 3.12.16, no uv ✅
docker logs hello
docker build ... (after a comment-only code change)                 # 5 s, deps layer CACHED

# --- breaking it ---
docker run -d --name hello-noport pagerless/hello:0.1              # 💥1 no -p
docker run -d --name hello-clash -p 8080:8000 pagerless/hello:0.1  # 💥2 port already allocated
docker run -d --name hello-local -p 8081:8000 pagerless/hello:0.1 \
  uvicorn app.main:app --host 127.0.0.1 --port 8000                # 💥3 wrong bind address
docker kill hello                                                  # 💥4 kill the process
docker inspect hello --format '{{.State.ExitCode}} {{.State.OOMKilled}}'
lsof -nP -iTCP:8080 -sTCP:LISTEN                                   # who owns port 8080?
docker rm -f hello hello-noport hello-local                        # cleanup
```

## 👀 What we observed
| Observation | Why it matters |
|---|---|
| On the Mac, `hostname` = `Tirths-MacBook-Air.local`; in the container, `d3c82751fe25` | The container has its own UTS namespace; inside Kubernetes this will be the **pod name** |
| `GREETING=namaste` appeared without rebuilding | Configure the same image per environment with env vars |
| Image **258 MB**: ~44 MB is our `.venv`, 4 kB our code, the rest the Python base image | The base image dominates; our app layers are small |
| `docker history` lists `ENV`, `USER`, `EXPOSE`, `CMD` as **0 B** | Metadata only, no files |
| Inside: user `appuser` (uid 10001), and **no `uv`** in the runtime image | Non-root ✅; the multi-stage build left build tools behind ✅ |
| Status went `health: starting` → `healthy` | HEALTHCHECK runs `/health` every 30 s (seen in logs as `127.0.0.1 … GET /health`) |
| First build ~6 min (338 s downloading the uv image); **rebuild after a code change: 5 s** | Build cache: everything up to `uv sync` was CACHED, only `COPY app` steps rebuilt |

### The four failure experiments
| # | What we did | What happened | Lesson |
|---|---|---|---|
| 💥1 | Ran without `-p` | `PORTS` showed `8000/tcp` (exposed, **not published**). App healthy *inside*, unreachable from the Mac | `EXPOSE` documents; `-p` publishes |
| 💥2 | Second container on `-p 8080` | `Bind for :::8080 failed: port is already allocated` | One host port → one container |
| 💥3 | Overrode CMD to `--host 127.0.0.1` | curl → `HTTP 000`, exit code **52 (empty reply)**, though the port *was* published | Inside a container, bind to `0.0.0.0` |
| 💥4 | `docker kill hello` | `Exited (137)`, `OOMKilled: false` | 137 = SIGKILL. In Phase 3 the memory-leak scenario will show 137 **with** `OOMKilled: true` |

### 🕵️ The surprise: something else on port 8080
After killing our container, `localhost:8080` **still returned HTTP 200**. `lsof` showed your **`orderbook` app** (from the order-book project) listening on `127.0.0.1:8080`.
- Docker had bound `0.0.0.0:8080` / `[::]:8080` (all addresses) while orderbook held `127.0.0.1:8080`. Different addresses, so **both could bind the same port at once, with no error.**
- The mysterious `GET /api/status 404` lines in our container's logs were **orderbook's web page polling its backend** and reaching our container by mistake.
- **Decision:** Pagerless services use host ports **8000–8004** (checked free), never 8080.

### 🧑‍💻 Your turn: `/info` and two versions side by side
Added `GET /info` → `{"version": os.getenv("APP_VERSION", "dev")}` plus 2 tests (**5 passed**), built `pagerless/hello:0.2`, ran both versions at once:
```bash
docker run -d --name hello-v1 -p 8001:8000 pagerless/hello:0.1
docker run -d --name hello-v2 -p 8002:8000 -e APP_VERSION=0.2 pagerless/hello:0.2
curl localhost:8001/info   # {"detail":"Not Found"}  ← images never change after they're built
curl localhost:8002/info   # {"version":"0.2"}
```
- Both containers listen on 8000 *inside* (separate network namespaces) but need different ports on the Mac.
- **Cache surprise:** this build reran `COPY pyproject.toml uv.lock` and `uv sync` (2.4 s), although we only touched code. The reason: **`uv.lock` had changed** from the httpx → httpx2 swap. Docker compares file **contents**, not meaning: httpx2 is a dev dependency that isn't even installed (`--no-dev`), but the changed file still invalidates the layer and every later step in that stage.
- Build context was only **157 kB** thanks to `.dockerignore` (no `.venv/`).
- Build output extras: `docker/dockerfile:1` = the Dockerfile parser version; *attestation manifest* = build provenance record; *manifest list* = multi-architecture index.
- Committed on the branch: `a82b54f`.

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `git add .` → `not a git repository` (twice) | 1) terminal was in `~`; 2) moving folders didn't copy `.git` | `cd` to the project, then `git init -b main` |
| Commit author was `tirthchaudhari@Tirths-MacBook-Air.local` | git identity never configured | `git config --global user.name/email` + `git commit --amend --reset-author --no-edit` |
| pytest warning: `Using httpx with starlette.testclient is deprecated; install httpx2 instead` | Starlette is moving its test client to `httpx2` (by httpx's author, published by the Pydantic org) | Swapped to `httpx2` from `services/hello`: `uv remove --dev httpx && uv add --dev httpx2`. Warning gone |
| First `curl` right after `docker run` returned an empty body | The app needs about a second to start; OrbStack accepted the connection before uvicorn was listening | Wait for `/health` to return 200 before using a container (Kubernetes **readiness probes** automate exactly this) |
| `localhost:8080` answered after our container was killed | The `orderbook` app also listens on 8080 | Use ports 8000–8004 |

## 🤔 Decisions made
- **Image pattern for every service:** multi-stage, uv, `--frozen --no-dev`, non-root UID 10001, `PYTHONUNBUFFERED=1`, HEALTHCHECK, explicit version tags (never `latest`).
- **uv version pinned** in the Dockerfile (`uv:0.13.8`) to match the Mac, so builds are reproducible.
- **Host ports 8000–8004** for Pagerless (8080 is taken by orderbook).
- One **git branch per roadmap step**, merged into `main` when the step is done.

## ✅ Check your understanding
1. We changed one comment in `main.py` and the rebuild took 5 s instead of 6 min. Which line of the Dockerfile made that possible, and what would happen if we replaced the two `COPY` lines with a single `COPY . .` at the top?
2. In 💥3 the port was published and the app was running, yet curl got an empty reply. Why?
3. The container's hostname changed from your Mac's name to `d3c82751fe25`. What is that value, and what will it be in Kubernetes?
4. What does exit code 137 mean, and why will it matter in Phase 3?

<details><summary>Answers</summary>

1. `COPY pyproject.toml uv.lock ./` **before** `RUN uv sync`, with the code copied afterwards. The install layer only depends on the lock file, so it stays cached. With `COPY . .` first, any file change (even a comment) invalidates that layer and everything after it, so all packages reinstall on every build.
2. uvicorn was bound to `127.0.0.1` **inside the container's own network namespace**. Traffic forwarded by `-p` arrives on the container's network interface, not its loopback, so nothing accepted it. Binding to `0.0.0.0` fixes it.
3. The short **container ID**. Each container gets its own hostname (UTS namespace). In Kubernetes it will be the **pod name** (e.g. `hello-7d9f8c-x2k4p`), which lets us see which replica answered a request.
4. 128 + 9: the process was killed with **SIGKILL** (signal 9). Kubernetes uses SIGKILL when a container exceeds its memory limit, so our Phase 3 memory-leak scenario will show **exit 137 + `OOMKilled: true`**, and Pagerless must learn to recognise it.
</details>

## 💼 Interview talking points
- "My images are multi-stage: build tools stay in the builder stage, and the runtime image only has the virtualenv and code, running as a non-root user with a health check."
- "I order Dockerfiles for cache efficiency. Dependency manifests are copied and installed before the source code, which took rebuilds from minutes to 5 seconds."
- "I debugged a silent port overlap: Docker bound `0.0.0.0:8080` while another app held `127.0.0.1:8080`, so no error was raised and traffic went to the wrong process. I found it with `lsof`."
- "Exit code 137 means SIGKILL. Combined with `OOMKilled: true` it means the memory limit was hit, which is a key signal for an AI SRE."

## ❓ Open questions / revisit later
- ✅ **Done:** swapped `httpx` → `httpx2` (`cd services/hello && uv remove --dev httpx && uv add --dev httpx2`). Tests: 3 passed, no warning. On the way we hit two "wrong folder" errors with uv (see TROUBLESHOOTING.md).
- Image is 258 MB, mostly the Python base image. Could try smaller bases (e.g. distroless) later, not now.
- Still open from 001: kubectl version skew (check in 0.3), OrbStack memory (raise before Phase 2), OrbStack licensing.

## ⏭ Next step
**0.3 Kubernetes fundamentals:** create a 3-node kind cluster, load the `hello` image into it, and run it as a Deployment with a Service: pods, replicas, self-healing, and load balancing across pods (watch the hostname change!).
