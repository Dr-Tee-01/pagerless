# Troubleshooting Log

Every error we hit, why it happened, and the fix. Search this file first when something breaks.

| Date | Step | Symptom (exact error) | Root cause | Fix |
|---|---|---|---|---|
| 2026-11-16 | 0.1 | `brew install` still running after 10 min | Slow downloads of large bottles (k9s is ~140 MB) | Run long installs in the background; check progress with `ls -t ~/Library/Caches/Homebrew/downloads` |
| 2026-11-16 | 0.1 | `fatal: not a git repository (or any of the parent directories): .git` | (1) The terminal was in `~`, not the project folder. (2) After moving the project to `~/Desktop/projects/pagerless`, the hidden `.git` folder wasn't copied | `cd ~/Desktop/projects/pagerless` then `git init -b main`. Check with `git rev-parse --show-toplevel`, which prints the repo root if you're inside one |
| 2026-11-16 | 0.1 | uv: `warning: ~/.local/bin is not on your PATH` | uv can install Python launchers there, but the shell doesn't search that folder | Harmless if you always use `uv run`. Otherwise run `uv python update-shell` and open a new terminal |

| 2026-11-16 | 0.1 | Commit author shows `you@Your-Mac.local` + "configured automatically" warning | git identity never set | `git config --global user.name "…"`, `git config --global user.email "…"`, then `git commit --amend --reset-author --no-edit` (only if not pushed) |
| 2026-11-16 | 0.2 | pytest: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead` | Starlette is moving its TestClient to `httpx2` | Harmless for now. To fix: `uv remove --dev httpx && uv add --dev httpx2` |
| 2026-11-16 | 0.2 | `curl` right after `docker run` returns an empty body | App still starting; port forwarding accepted the connection first | Poll `/health` until 200 before using the container |
| 2026-11-16 | 0.2 | `Bind for :::8080 failed: port is already allocated` | Another container already published that host port | Use a different host port (`-p 8001:8000`) or remove the other container |
| 2026-11-16 | 0.2 | curl → `HTTP 000`, exit code 52 (empty reply) although `-p` is set | App bound to `127.0.0.1` inside the container | Bind to `0.0.0.0` (`uvicorn --host 0.0.0.0`) |
| 2026-11-16 | 0.2 | `localhost:8080` answers even with no container running; odd requests (`GET /api/status`) in container logs | **orderbook** app listens on `127.0.0.1:8080`. Docker bound `0.0.0.0:8080`, so both coexisted silently | `lsof -nP -iTCP:8080 -sTCP:LISTEN` to find the owner. Pagerless uses ports **8000–8004** |
| 2026-11-16 | 0.2 | `uv`: `error: No pyproject.toml found in current directory or any parent directory` | Ran from the repo root; each service's `pyproject.toml` lives in `services/<name>/`, and uv only searches the current folder and *upwards* | `cd services/hello` first, or `uv --directory services/hello <command>` |
| 2026-11-16 | 0.2 | `uv run pytest` → `error: Failed to spawn: pytest … No such file or directory (os error 2)` | Ran from the repo root: no `pyproject.toml` found, so `uv run` used **no project environment**, and pytest only exists in `services/hello/.venv` | `cd services/hello` (prompt should say `hello %`), then `uv run pytest -q` |
| 2026-11-17 | 0.3 | `WARNING: version difference between client (1.33) and server (1.37) exceeds the supported minor version skew of +/-1` | OrbStack's bundled kubectl is old | `brew install kubectl`; check `command -v kubectl` → `/opt/homebrew/bin/kubectl` (ADR-0005) |
| 2026-11-17 | 0.3 | `command terminated with exit code 137` from `kubectl exec` during a rollout | The pod you exec'd into was replaced by the rollout | Run test tools in a separate pod (`kubectl run tester …`) |
| 2026-11-17 | 0.3 | A few requests fail during every rolling update | SIGTERM and removal from Service endpoints happen at the same time | Add `lifecycle.preStop.sleep.seconds: 5` to the container |
| 2026-11-17 | 0.3 | Pod `ImagePullBackOff` / `ErrImagePull`; `rollout status` → `timed out waiting for the condition` | Image tag doesn't exist, or wasn't loaded into kind | Check the tag; `kind load docker-image <img> --name pagerless`; to recover now: `kubectl rollout undo deployment/<name>` |
| 2026-11-17 | 0.3 | `rollout undo` warns about `last-applied-configuration` | Rollback changed the cluster but not your YAML file | Make the YAML file match the rolled-back state before the next `kubectl apply` |
| 2026-11-17 | 1.1 | `ModuleNotFoundError: No module named 'tomllib'` | Ran macOS's Python 3.9 (`python3`) instead of the project's 3.12 | Use `uv run python …` for anything project-related |
| 2026-11-17 | 1.1 | catalog `/ready` → `database unreachable` when run **in a container** (works on the Mac) | `localhost` inside a container is the container itself | Put both on a Docker network (`shop-net`) and use `MONGO_URL=mongodb://shop-mongo:27017` |
| 2026-11-17 | 1.1 | catalog `/products` → 503 `database unavailable` (log: `Connect call failed ('127.0.0.1', 27017)`) | MongoDB is stopped | `docker compose up -d mongo`. catalog reconnects by itself |
| 2026-11-17 | 1.1 | catalog tests fail with connection errors | Tests use the real dev MongoDB | Start it first: `docker compose up -d mongo` |
| 2026-11-17 | 1.1 | Recreating the Mongo container took >2 min | Unconfirmed (Mac may have paused) | Usually a few seconds; check `docker logs shop-mongo` |
| 2026-11-17 | 1.2 | zsh: `command not found: docker exec shop-redis redis-cli` | Stored a command in a variable (`$R`); zsh doesn't split variables into words | Use a function: `R(){ docker exec shop-redis redis-cli "$@"; }` |
| 2026-11-17 | 1.2 | Cart holds more of a product than its stock under concurrent adds | Check-then-act race | Atomic Lua script (`store.ADD_IF_IN_STOCK`) |
| 2026-11-17 | 1.2 | cart returns 503 `cart storage unavailable` **once** right after Redis restarts (log: `Connection closed by server`) | Stale pooled connections | redis-py `retry=Retry(ExponentialBackoff(...), 3)` + `retry_on_error=[ConnectionError, TimeoutError]` |
| 2026-11-17 | 1.2 | cart: adding returns 503 `catalog unavailable` (log: `ConnectError: All connection attempts failed`) | catalog isn't running, or `CATALOG_URL` is wrong | Start catalog; in containers use `CATALOG_URL=http://catalog:8000` on `shop-net` |
| 2026-11-17 | 1.2 | Redis data gone after restart | Persistence off (`--save "" --appendonly no`) or no volume | `--appendonly yes` + `-v shop-redis-data:/data` (`docker compose up -d redis`) |
| 2026-11-17 | 1.3 | Port 8000 already in use | Another project (`python -m modlab.server`) | Gateway uses 8005/8006. Find owners with `lsof -nP -iTCP:<port> -sTCP:LISTEN` |
| 2026-11-17 | 1.3 | zsh: `no matches found: localhost:8005/api/products?limit=1` | zsh treats unquoted `?` / `*` as filename patterns | Quote the URL: `curl 'localhost:8005/api/products?limit=1'` |
| 2026-11-17 | 1.3 | A process left frozen after a script error | `kill -STOP` ran but the script exited before `kill -CONT` | `kill -CONT <pid>`; in scripts use `trap 'kill -CONT <pid>' EXIT` |
| 2026-11-17 | 1.3 | gateway 502 `catalog unreachable` | catalog not running / wrong `CATALOG_URL` | Start it; in containers `CATALOG_URL=http://catalog:8000` |
| 2026-11-17 | 1.3 | gateway 504 `catalog timed out` | catalog alive but not answering within 3 s (hung, overloaded, frozen) | Check the catalog process, its DB, and `kill -CONT` if frozen |
| 2026-11-17 | 1.3 | Every request gets 429 | Bucket empty for that user (or the limits are configured too low) | Wait `Retry-After` seconds; check `RATE_LIMIT_CAPACITY` / `RATE_LIMIT_REFILL_PER_SEC` |
| 2026-11-17 | 1.3 | No `X-RateLimit-*` headers; log `rate limiter unavailable … (fail-open)` | Limiter can't reach Redis | `docker compose up -d redis` |
| 2026-11-17 | 1.4 | `docker compose up` fails: port 27017 / 6379 already allocated | Old hand-started containers (`shop-mongo`, `shop-redis`) still running | `docker rm -f shop-mongo shop-redis` (volumes are kept) |
| 2026-11-17 | 1.4 | A service never starts; others wait forever as `Waiting` | Its dependency's healthcheck never passes | `docker compose ps` (which one is unhealthy?) + `docker compose logs <svc>` |
| 2026-11-17 | 1.4 | catalog didn't start; `seed` shows `Exited (1)` | The seed job failed, so `service_completed_successfully` blocks catalog | `docker compose logs seed` |
| 2026-11-17 | 1.4 | `docker kill`ed container isn't restarted despite `restart: unless-stopped` | Docker treats kill/stop as deliberate | `docker compose start <svc>` |
| 2026-11-17 | 1.4 | `kill -9 1` inside a container does nothing | PID 1 ignores unhandled signals sent from inside its namespace | SIGTERM, or `docker compose kill <svc>` from outside |
| 2026-11-17 | 1.4 | All products / carts gone after a restart | `docker compose down -v` deletes volumes | Use plain `down`; the seed job refills products on the next `up` |
| 2026-11-17 | 1.4 | zsh: `no matches found: --include=*.py` | Unquoted `*` is a glob in zsh | Quote it: `--include='*.py'` |
| 2026-11-17 | 1.5 | `kind load docker-image mongo:8.0` → `ctr: content digest sha256:… not found` | Multi-platform image; only this Mac's platform layers exist locally | `docker save --platform linux/arm64 mongo:8.0 -o m.tar && kind load image-archive m.tar --name pagerless` (`scripts/k8s-up.sh` does this) |
| 2026-11-17 | 1.5 | Pods `ImagePullBackOff` on a new cluster | Images not loaded into kind (our old script's check wrongly said they were) | `./scripts/k8s-up.sh` (now verifies with `crictl inspecti`); pods recover by themselves once images exist |
| 2026-11-17 | 1.5 | `mongo-0` `Pending`: `didn't match PersistentVolume's node affinity` | Its local disk is on a cordoned/drained node | `kubectl uncordon <node>` |
| 2026-11-17 | 1.5 | Changed `k8s/shop/config.yaml`, applied, nothing changed | Env vars are read only at pod start | `kubectl -n shop rollout restart deployment/<name>` |
| 2026-11-17 | 1.5 | `mongosh`: `requires authentication` / `redis-cli`: `NOAUTH` | Auth is on (by design) | Use the credentials from the Secrets (see the cheatsheet) |
| 2026-11-17 | 1.5 | `kubectl apply` warns `missing the kubectl.kubernetes.io/last-applied-configuration annotation` | Object first made with `kubectl create` | Create declaratively (`create --dry-run=client -o yaml \| kubectl apply -f -`); harmless, patched automatically |
| 2026-11-17 | 1.5 | `sed: -e expression #1: unknown option to s` | Replacement text contained `/` | Use another delimiter: `sed 's#a#b#'` |
| 2026-11-17 | 1.5 | After a drain, all pods stay on one node | Kubernetes doesn't rebalance running pods | `kubectl -n shop rollout restart deployment/<name>` |
| 2026-11-17 | 1.6 | `exit code 127` when running `timeout …` | `timeout` is a Linux command; macOS doesn't have it | Use the tool's own limit (`--run-time`) or `brew install coreutils` (`gtimeout`) |
| 2026-11-17 | 1.6 | Locust ignores `--run-time` and runs forever | With a `LoadTestShape`, `--run-time/--users/--spawn-rate` are ignored unless the shape reads them | Our `TrafficShape.tick()` reads `parsed_options.run_time` and returns `None` to stop |
| 2026-11-17 | 1.6 | Stress test: 82–98% failures, all `429 rate limited`, p50 1 ms | Users without think time exceed the per-user rate limit | Realistic think time, or temporarily lift the limit (and restore it from the file afterwards) |
| 2026-11-17 | 1.6 | `kubectl logs -l app=gateway` shows only a few lines | With `-l`, kubectl defaults to `--tail=10` per pod | Add `--tail=-1` |
| 2026-11-17 | 1.6 | Right after `rollout status` says done, a request still shows the OLD setting | Old pods keep serving during their preStop sleep until traffic moves away | Wait a few seconds before verifying a rollout |
| 2026-11-17 | 1.6 | Blocked: `sleep N` followed by other commands | The harness blocks long foreground sleeps | Wait for a condition: `until <check>; do sleep 2; done` |
| 2026-11-17 | 2.1 | Grafana stat shows "No data" when nothing is wrong | Query returns no series (e.g. no 5xx at all) | Append `or vector(0)` |
| 2026-11-17 | 2.1 | "Pods not ready" > 0 while everything works | Completed Job pods are never ready | Count Running-and-not-ready + Pending (see `build_shopverse.py`) |
| 2026-11-17 | 2.1 | A pod is NotReady but still receives requests | Callers' keep-alive connections; readiness only steers new connections | Expected behaviour (journal 010). Limit connection lifetime if it matters |
| 2026-11-17 | 2.1 | Prometheus targets permanently down (etcd, scheduler, controller-manager, kube-proxy) on kind | Bound to localhost inside kind | Disabled in `k8s/observability/values.yaml` |
| 2026-11-17 | 2.1 | Our pods missing from Prometheus targets | PodMonitor selector/port name mismatch, or `METRICS_PORT` unset | Port must be named `metrics`, pods labelled `app`; check `curl localhost:8009/api/v1/targets` |
| 2026-11-17 | 2.1 | Leak check reports `❌  leaked` with a blank secret name | zsh doesn't word-split `$pair`, so values were empty and `grep -F ""` matches everything | Use `./scripts/check-secrets.sh` (bash, refuses empty values) |
| 2026-11-17 | 2.2 | `The Job "seed" is invalid: spec.template: Invalid value` on apply | Job templates are immutable (the image changed) | `kubectl -n shop delete job seed` then apply (k8s-up.sh does this) |
| 2026-11-17 | 2.2 | `Error: failed to update the following repositories` | Chart repo unreachable for a moment | Retry; k8s-up.sh now continues with the cached index |
| 2026-11-17 | 2.2 | New code not running after a rebuild with the same tag | Nodes already have that tag; k8s-up.sh checks images by name | Never reuse tags: bump the version for every code change |
| 2026-11-17 | 2.2 | LogQL filter like `{…, logger!="access"}` has no effect | `logger` is a JSON field, not a Loki label | `{…} \| json \| logger != "access"` |
| 2026-11-17 | 2.2 | Grouping errors by `msg` gives one group per request | Variables embedded in the message | Constant `msg`, details in `extra={…}` fields |
| 2026-11-17 | 2.2 | `Error -2 connecting to redis:6379. Name or service not known` | Headless Service with 0 pods: no DNS record | Bring Redis back (`kubectl -n shop scale statefulset/redis --replicas=1`) |
| 2026-11-17 | 2.2 | No logs in Loki for a pod | Namespace not in Alloy's list, or Alloy can't read logs | `kubectl -n observability logs deploy/alloy`; check `alloy-values.yaml` namespaces |
| 2026-11-17 | 2.3 | App logs: `Transient error … port=4318` / `Failed to export spans batch` | Tempo not running yet (apps started first) or unreachable | Install observability before the shop (k8s-up.sh step 5); check `kubectl -n observability get pod tempo-0` |
| 2026-11-17 | 2.3 | `helm template` Tempo: `error calling include … _ports.tpl` | `tempo.receivers.jaeger: null`; chart 1.24.4 reads it unconditionally | Keep the default receivers |
| 2026-11-17 | 2.3 | Test expected `traceparent` ending `-01`, got `-03` | W3C "random trace id" flag (bit 2) | Check the sampled bit (`int(flags,16) & 1`), not the whole byte |
| 2026-11-17 | 2.3 | Traces broken into separate pieces per service | Missing `traceparent` on an outgoing call (httpx2 has no instrumentation) | Use `tracing.client_span()` around every outgoing call |
| 2026-11-17 | 2.3 | 504s from the gateway while the upstream has 0 pods | `ConnectTimeout`: ICMP rejections rate-limited (1/s), so TCP SYN retries outlast the 3 s timeout | Expected; restore the pods. Check spans' `error.type` |
| 2026-11-17 | 2.3 | A wrapper script reports exit 1 although the real command succeeded | Last command `[ $rc != 0 ] && …` returns 1 when rc = 0 | Use `if …; then …; fi` or end with `; true` |
| 2026-11-17 | 2.3 | Can't open Grafana Explore anonymously | Explore needs the Editor role | Use the dashboard's trace panel, or log in as admin |
| 2026-11-17 | 3.1 | Chaos experiments "succeed" but nothing happens | chaos-daemon uses the wrong container runtime (chart default `docker`) | `chaosDaemon.runtime: containerd`, `socketPath: /run/containerd/containerd.sock` |
| 2026-11-17 | 3.1 | Experiment: `Selected=False`, event `Failed to select targets: no pod is selected` | Target namespace isn't annotated `chaos-mesh.org/inject: enabled` (the fence), or the labels don't match | Intended for anything but `shop`; otherwise check `selector` labels |
| 2026-11-17 | 3.1 | Gateway 504 "cart timed out" when cart can't reach Redis | cart's retry budget longer than the gateway's timeout (fixed in cart 0.7) | Keep the total retry budget < caller timeout (cart test enforces it) |
| 2026-11-17 | 3.1 | Experiment results look odd: "baseline" already high | The previous experiment's effects still inside the baseline window | Wait ~2 min between experiments |
| 2026-11-17 | 3.1 | `Blocked: sleep N followed by …` | Harness rule against leading long sleeps | Until-loops on real conditions; `run_in_background` |
| 2026-11-17 | 3.2 | Runner waits forever: "waiting for steady state" | Shop not healthy, no shoppers, or a chaos object still exists | Check the printed state; `python -m runner cleanup`; `kubectl get podchaos,networkchaos,stresschaos -A` |
| 2026-11-17 | 3.2 | Time-to-recover looks too long | A long `rate()` window in the recovery check lags behind reality | Steady state uses 30 s windows |
| 2026-11-17 | 3.2 | `port-forward to pod/mongo-0 not ready on :27018` | Port in use or mongo-0 not running | `lsof -nP -iTCP:27018`; `kubectl -n shop get pod mongo-0` |
| 2026-11-17 | 3.3 | `helm upgrade tempo`: `UPGRADE FAILED: resource StatefulSet/observability/tempo not ready… 1 pods have failed`; tempo-0 `CrashLoopBackOff`, last state `OOMKilled` exit 137 | Tempo keeps the current trace block in memory (default up to 30 min / 500 MB) and needs extra memory to complete it; it reached 509 Mi against a 512 Mi limit | `tempo.ingester.max_block_duration: 5m`, `max_block_bytes: 50000000`, limit 1 Gi (`k8s/observability/tempo-values.yaml`) |
| 2026-11-17 | 3.3 | Fixed Tempo's limit, but tempo-0 still crash-loops **with the old 512 Mi limit** | StatefulSet `OrderedReady` waits for the current pod to be Ready before replacing it; a crash-looping pod never is (`currentRevision` ≠ `updateRevision`) | **Forced rollback**: `kubectl -n observability delete pod tempo-0` |
| 2026-11-17 | 3.3 | New tempo-0 (1 Gi) still OOMKilled right after `completing block … e1af4d39…` | One leftover 23 MB WAL block built under the old defaults needs > 1 Gi to complete | Scale to 0, **move** (not delete) the block to `/var/tempo-quarantine` on the node (`docker exec pagerless-worker2 …`), scale to 1 |
| 2026-11-17 | 3.3 | `k8s-up.sh` "exit 0" in the background-task notice although it failed | The command ended with `echo "exit=$?"`, so the task's own exit code was echo's | Save `rc=$?` and `exit $rc`; read the log, not the notice |
| 2026-11-17 | 3.3 | `helm`: `level=WARN msg="this chart is deprecated"` | `grafana/tempo` 1.24.4 has `deprecated: true` in Chart.yaml (`helm show chart grafana/tempo --version 1.24.4`) | Works; migrating to Grafana's newer Tempo chart is a later task |
| 2026-11-17 | 3.3 | `rollout undo`: `Warning: resource deployments/catalog was previously managed with 'kubectl apply'. Rolling back will not update … last-applied-configuration` | `undo` changes the live object but not the annotation `kubectl apply` diffs against | Harmless here: git still says the good version, so the next `kubectl apply -k` matches. Fix forward in git for anything permanent |
| 2026-11-17 | 3.3 | Crash traceback in the logs gave the answer away (`/app/app/faults.py`, comment `bad-release scenarios only`) | Python prints the failing source line **with its comment** plus file/function names | Module renamed `app/pricing.py`, neutral names, explanations only in docstrings; test `test_tracebacks_do_not_give_the_answer_away` |
| 2026-11-17 | 3.3 | Unhandled-exception log lines ("Exception in ASGI application") have no `request_id`/`trace_id` | Uvicorn logs them after our logging middleware has exited, so the request context is gone | **Fixed 2026-11-18:** `logs.install` catches them while the context is active (logger `unhandled`), marks the span ERROR, returns 500 (catalog 0.10, cart 0.8, gateway 0.7) |
| 2026-11-17 | 4.1 | Gemini `HTTP 429 RESOURCE_EXHAUSTED … generate_content_free_tier_requests, limit: 20, model: gemini-3.8-flash … retry in 16h46m` | Free tier: 20 requests/day **per project per model**, already used today | Use another model (`gemini-3.1-flash-lite`); `FallbackClient` via `GEMINI_MODELS`; paid tier is a user decision |
| 2026-11-17 | 4.1 | Gemini `HTTP 503 UNAVAILABLE: This model is currently experiencing high demand` | Popular model overloaded | Client retries 2 s, 4 s, then the next model |
| 2026-11-17 | 4.1 | `uv add httpx2` → `Expected a Python module at: src/pagerless/__init__.py` | `uv_build` builds the package to install it; the package file was missing | Create `src/pagerless/__init__.py` first |
| 2026-11-17 | 4.1 | `SyntaxError: f-string expression part cannot include a backslash` | macOS `python3` is 3.9; backslashes in f-string expressions need 3.12 | Build the string outside the f-string, or run with `uv run` (3.12) |
| 2026-11-17 | 4.1 | `GEMINI_API_KEY is not set (put it in .env, never in code)` | No `.env` at the repo root, or the variable missing | `cp .env.example .env`, fill in the key (`chmod 600 .env`) |
| 2026-11-17 | 4.2 | Agent's events show `PodChaos sb-… Applied` / `FinalizerInited` | Chaos Mesh records events about its experiment objects in the target namespace (`shop`) | Events tool uses `fieldSelector=involvedObject.apiVersion!=chaos-mesh.org/v1alpha1` and filters again |
| 2026-11-17 | 4.2 | `chaos-daemon-…` pods in a `max by (pod) (…)` metric result | `by (pod)` drops the `namespace` label, so a namespace filter can't see it | Drop series with any label value containing "chaos"; refuse chaos queries |
| 2026-11-17 | 4.2 | Tool result `{"truncated": true, "partial": "{…"}` (broken JSON) | Text cut at the 6,000-char cap | `shrink()` halves the longest list instead |
| 2026-11-17 | 4.2 | httpx2 `DeprecationWarning: verify=<str> is deprecated` | Passing a CA file path to `verify=` | `verify=ssl.create_default_context(cafile=path)` |
| 2026-11-17 | 4.2 | `Kubernetes API 403: secrets is forbidden: User "system:serviceaccount:pagerless:pagerless-agent"…` | **Expected**: the agent is read-only by design | Nothing to fix; if a real tool needs more, change `k8s/pagerless/rbac.yaml` and review ADR-0019 |
| 2026-11-17 | 4.3 | Loki `HTTP 400: maximum number of series (500) reached for a single query` | `sum by (msg)` over access logs whose messages contain product ids | Normalise ids with `label_format msg=… regexReplaceAll "[0-9a-f]{24}"`; don't also replace status codes |
| 2026-11-17 | 4.3 | Agent says a release is hours old although it went out a minute ago | Re-releasing an identical template reuses the old ReplicaSet (creation time unchanged) | Use the Deployment's `Progressing` condition `lastUpdateTime` (`rollout.last_change_s_ago`) |
| 2026-11-17 | 4.3 | Agent cites errors that the current fault can't cause | Evidence left over from the previous scenario inside the tools' look-back windows | Time-window rule in the prompt; space runs ≥ 15 min |
| 2026-11-17 | 4.3 | Network fault ended mid-investigation | Chaos Mesh `duration` (60-120 s) is separate from the runner's observe time | `runner run … --observe N` also sets the duration |
| 2026-11-18 | 4.4 | Agent: `bad_deploy → cart (release cart:0.7)` during a cart↔Redis partition; 0.7 was 18 h old | Model misread raw seconds (65450) and Available=False as "newly deployed" | Tools add `last_change: "18h 11m ago"`; prompt: a release is a suspect only if it went out minutes before the symptoms |
| 2026-11-18 | 4.4 | Waiting loop found "No such file" for the eval log | The background command was still in its planned `until` wait; the log is created when the eval starts | Wait on the task, not the file; check `date -u` against the start time |
| 2026-11-18 | 4.4 | 3 of 10 eval runs (all bad-deploy) produced no result and no error message | `scenarios.py` was edited (catalog good image 0.9 → 0.10) 1 min before the eval started; the start gate raised *"catalog is not on pagerless/catalog:0.10"* and the harness returned the error without printing it | Re-ran those runs from a `git worktree` of the committed code; the harness now prints skipped runs and stores `code.commit`/`code.dirty`. Run evals from a clean checkout |
| 2026-11-18 | 4.4 | `ModuleNotFoundError: No module named 'runner'` running a script from the scratchpad with `uv run python` | Python puts the script's own folder on the path, not the current folder | `PYTHONPATH=<project dir> uv run python script.py` |
| 2026-11-18 | 4.4 | Agent answered `none` (confidence 1.0) for `cpu-stress-gateway` | The alert "p95 above 1 s" was false: CPU stress raised gateway p95 from 23 ms to ~80 ms | Known-unfair scenario in eval v1; alerts must be true when sent (Phase 6 detectors) |
| 2026-11-18 | 4.4 | Agent called a network delay `cpu_saturation` | It read the counter `container_cpu_cfs_throttled_periods_total` raw (grows forever) instead of `rate(...[1m])` | Candidate general prompt rule for v2: counters only mean something inside `rate()` |

## General debugging checklist (Docker)
1. `docker ps -a`: is it running? What's the status/exit code?
2. `docker logs <name>`: what did the app print?
3. `docker inspect <name> --format '{{.State.ExitCode}} {{.State.OOMKilled}}'`: why did it stop? (137 = SIGKILL, 1 = app error)
4. `docker exec -it <name> sh`: look around inside.
5. Port problems? `docker ps` (PORTS column) + `lsof -nP -iTCP:<port> -sTCP:LISTEN`.

## General debugging checklist (Kubernetes)
1. `kubectl get pods -A`: anything not `Running`/`Ready`?
2. `kubectl describe pod <name> -n <ns>`: read the **Events** section at the bottom.
3. `kubectl logs <pod> -n <ns> --previous`: logs from the *crashed* container.
4. `kubectl get events -n <ns> --sort-by=.lastTimestamp`: what happened recently?
5. Out of memory on the Mac? `docker stats` and check the OrbStack memory usage.
