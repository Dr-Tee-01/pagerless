# 04 — Docker: images, layers, Dockerfiles, ports

## In one sentence
A **Dockerfile** is a recipe; `docker build` follows it to produce an **image** (a stack of read-only layers); `docker run` starts a **container** from that image, an isolated process with its own filesystem, network and limits.

## Analogy: a recipe, a frozen meal, a served plate
| Docker | Kitchen |
|---|---|
| **Dockerfile** | The recipe, written step by step |
| **Layer** | One step of the recipe, already done and saved ("onions chopped") |
| **Build cache** | Reusing steps already done, as long as nothing before them changed |
| **Image** | A frozen meal: finished, sealed, identical every time |
| **Container** | That meal heated and served: a running instance. Ten plates can come from the same frozen meal |
| **Registry** (Docker Hub, ghcr.io) | The supermarket freezer, where images are shared |
| **Tag** (`pagerless/hello:0.1`) | The label on the package: name + version |

## How it works

### Dockerfile instructions we used
| Instruction | What it does | Creates a layer? |
|---|---|---|
| `FROM image AS name` | Start from a base image; `AS` names the stage | Base layers |
| `COPY src dest` | Copy files from the build context (or `--from=` another stage/image) | ✅ |
| `RUN command` | Run a command at **build** time (install packages, create users) | ✅ |
| `ENV KEY=value` | Set environment variables | metadata |
| `WORKDIR /app` | `cd` for the following instructions (creates the folder) | metadata |
| `USER appuser` | Run following steps, and the container, as this user | metadata |
| `EXPOSE 8000` | **Documentation only**: which port the app uses. Does *not* publish it | metadata |
| `HEALTHCHECK` | Command Docker runs periodically to mark the container healthy or unhealthy | metadata |
| `CMD [...]` | The default command when the container **starts** (runtime, not build time) | metadata |

### Layers and the build cache
Each `RUN`/`COPY` creates a layer. On rebuild, Docker walks the Dockerfile top-down and **reuses each layer from cache until the first instruction whose inputs changed**. Everything after that point is rebuilt.

That's why we copy dependency files **before** code:
```dockerfile
COPY pyproject.toml uv.lock ./    # changes rarely
RUN uv sync ...                   # slow: cached until the lock file changes ✅
COPY app ./app                    # changes often: only this layer rebuilds
```
If we did `COPY . .` first, **every code edit would re-install all packages**.

### Multi-stage builds
```
 Stage "builder"                         Stage "runtime" (the final image)
 python:3.12-slim                        python:3.12-slim
 + uv binary            ──COPY --from──► + /app/.venv  (finished packages)
 + uv download cache                     + /app/app    (code)
 + .venv + code                          + non-root user
 (thrown away)                           (shipped)
```
Only the last stage becomes the image. Build tools, caches and compilers stay behind, giving a **smaller image with less attack surface**.

### Image vs container
- **Image:** read-only, has an ID and tags, stored locally or in a registry.
- **Container:** image + a thin **writable layer** + a running process. Delete the container and its writable layer (any files it wrote) **is gone**. This is why databases need **volumes** (step 1.4).

### Ports: why we need `-p`
A container has its **own network namespace**, its own private "localhost".
- `uvicorn --host 0.0.0.0` listens on all of the *container's* interfaces. With `127.0.0.1` it would only accept connections from inside the container.
- `docker run -p 8080:8000` **publishes** the port: traffic to your Mac's `localhost:8080` is forwarded to the container's port `8000`. Format: `-p HOST:CONTAINER`.
- Without `-p`, the app runs fine but **nothing outside the container can reach it**.

### Environment variables: the same image, configured differently
`docker run -e GREETING=namaste …` injects config at runtime **without rebuilding**. This is the standard way to configure containers ("12-factor app"): the same image runs in dev, staging and prod with different env vars. Kubernetes does the same with ConfigMaps and Secrets (step 1.5).

### Why run as non-root?
By default a container's process runs as **root**. If an attacker exploits the app, root inside the container makes escaping to the host, or tampering with the container, much easier. `USER appuser` (UID 10001) limits the damage. Kubernetes can **enforce** this (`runAsNonRoot: true`).

## How Pagerless uses it
- Every ShopVerse service and every Pagerless component gets this same multi-stage, non-root pattern.
- `socket.gethostname()` in a container returns the **container ID**, and in Kubernetes the **pod name**. We'll use this to see which replica answered a request (load balancing).
- `HEALTHCHECK` here becomes **liveness/readiness probes** in Kubernetes (step 1.5), which is how Kubernetes, and later Pagerless, knows a service is broken.
- Image **tags** (`:0.1`, `:0.2`) are how we'll create the "bad deploy" scenario and roll it back (step 3.3).

## Common mistakes
- **Using the `latest` tag.** It's ambiguous: you can't tell which version is running or roll back to it. Always use explicit tags.
- **`COPY . .` before installing dependencies.** Kills the build cache.
- **No `.dockerignore`.** Sends `.venv/`, caches and possibly `.env` secrets into the build, making it slow and leaking secrets into the image.
- **Listening on `127.0.0.1` inside the container.** The port is published but connections are refused.
- **Confusing `EXPOSE` with `-p`.** `EXPOSE` only documents; `-p` publishes.
- **Storing data in the container's writable layer.** Gone when the container is removed. Use volumes.
- **Secrets in `ENV` or `COPY`.** Anyone with the image can read them with `docker history` / `docker inspect`.

## Interview questions
1. What's the difference between an image and a container?
2. How does Docker's build cache work, and how do you order a Dockerfile to make the most of it?
3. Why use multi-stage builds?
4. A container is running and `-p 8080:8000` is set, but `curl localhost:8080` fails with "connection reset". What's the most likely cause?
5. What's the difference between `RUN` and `CMD`?
6. Why shouldn't containers run as root?

<details><summary>Answers</summary>

1. An image is a read-only, layered template. A container is a running instance of it with a writable layer and its own process, network and filesystem namespaces. Many containers can share one image.
2. Each instruction produces a layer keyed by its inputs. On rebuild, layers are reused until the first changed instruction, and everything after is rebuilt. Put rarely-changing steps first (base image, system packages, dependency install from the lock file) and frequently-changing ones last (application code).
3. To keep build-time tools and caches out of the final image: smaller images, faster pulls and deploys, less attack surface. It also lets one Dockerfile hold the build and runtime environments.
4. The app is listening on `127.0.0.1` **inside** the container, so it rejects connections arriving through the container's network interface. Bind to `0.0.0.0`.
5. `RUN` executes at **build time** and its result is saved as a layer (e.g. installing packages). `CMD` is the default command executed when a container **starts**.
6. If the app is compromised, root inside the container gives the attacker far more power (modifying the container, exploiting kernel or runtime bugs to escape to the host). Least privilege limits the blast radius.
</details>
