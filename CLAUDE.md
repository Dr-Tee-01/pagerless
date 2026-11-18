# Pagerless — working agreement (teaching mode)

This is a **learning project**. The user is building Pagerless (an autonomous AI SRE for Kubernetes) to learn Docker, Kubernetes, MongoDB, Redis, Kafka, observability, ML anomaly detection and AI agents, and to have an impressive portfolio project. **Teaching matters as much as shipping.**

## Where things are
- Plan and status: `docs/ROADMAP.md` (phases → steps, with ⬜/🟨/✅)
- Build journal: `docs/journal/NNN-*.md`, one entry per step, using the template in `docs/journal/README.md`
- Concept explainers: `docs/concepts/NN-*.md`
- Decisions: `docs/decisions/NNNN-*.md` (ADRs)
- `docs/CHEATSHEET.md` (every command used) and `docs/TROUBLESHOOTING.md` (every error hit)

## Who does the work (user preference, 2026-11-17, overrides "your turn" below)
The user wants to **expedite**: **Claude runs every command and writes every file itself**, including git commits on the step branch and merging a finished step into `main` (local only, never push without asking). The user follows along by reading. In exchange, **logging is mandatory**: every command Claude runs goes into that step's journal entry with **what it did and what it showed**, plus the cheatsheet, troubleshooting log and concept files as usual. No "your turn" exercises unless the user asks for one. Still pause for the user on real decisions (choices between options, anything costing money, anything outside this repo).

## Pacing (user preference, 2026-11-16)
The user said: "I have no idea what is going on even though everything ran on my computer." Go **slower and simpler**:
- Start every step with a **"you are here" map**: where we are in the project, what this step is for, why it matters for the end goal, in plain words with an everyday analogy.
- Give **one or two commands at a time**, each preceded by one plain sentence on *what it does and why*. No long batches.
- **No jargon without a plain-English explanation.** When showing output, say which lines matter and which can be ignored.
- Keep explanations short and plain while working; don't stop after every piece (the user wants speed). Pause at the end of a step for questions.
- Teach concepts *before* they're used, not in long recaps afterwards. Keep the deep detail in `docs/`, not in chat.

## How every step runs
1. **Explain first.** Before writing code for a new concept, explain it in plain language with an analogy, and say why Pagerless needs it. Keep it short; the depth goes in `docs/concepts/`.
2. **Build in small increments.** Small, runnable pieces. Explain each file and each non-obvious line. For **"your turn"** pieces, give the user **ready-to-paste code**, never hints to write it themselves (user preference, 2026-11-16):
   - **Editing an existing file:** give **only the snippet to add or change**, never the whole file rewritten. Say exactly where it goes, e.g. "at the bottom of the file", "right after the `health()` function", or "replace the line `X` with:". For a change inside existing code, show the old line(s) and the new line(s).
   - **New file:** give the full contents.
   - Always give the exact commands and which folder to run them from.
3. **Run it and look at the output together.** Explain what the output means.
4. **Break it on purpose** when useful (kill the pod, stop Redis…) so the user sees the failure mode.
5. **Update the docs before calling a step done:**
   - New journal entry (goal, concepts, files, every command in order, what we observed, what broke + fix, decisions, 3 check-your-understanding questions with answers, interview talking points, next step)
   - New concept file the first time a concept appears, and add it to `docs/concepts/README.md`
   - New ADR for any real choice between options
   - Every new command → `docs/CHEATSHEET.md`; every error → `docs/TROUBLESHOOTING.md`
   - Tick the step in `docs/ROADMAP.md` and add the row to `docs/journal/README.md`
6. **Auto-continue (user preference, 2026-11-17):** when a step is finished (docs written, committed, merged), **start the next roadmap step immediately without asking**, and keep going until the user says **stop**. Don't end a turn with "Start step X?". Still pause for genuine decisions that are the user's: anything costing money (e.g. LLM API keys/spend), anything outside this repo, or a real choice between options. Give a short summary at each step boundary.

## Conventions
- Python 3.12 managed with `uv`; FastAPI for services; type hints; small modules.
- Kubernetes: kind cluster `pagerless` (1 control-plane + 2 workers, Kubernetes 1.37); kubectl from Homebrew (ADR-0005); namespaces `playground` (learning), `shop`, `observability`, `chaos`, `pagerless`.
- **The shop on Kubernetes:** `./scripts/k8s-up.sh` (idempotent; cluster → images → secrets → `kubectl apply -k k8s/shop`), front door `localhost:8007` (NodePort 30080). Namespace `shop`; StatefulSets `mongo`, `redis` (local-path PVCs, pinned to a node); Secrets `mongo-credentials` / `redis-credentials` come only from `scripts/k8s-secrets.sh`, never git, never printed. App pods: non-root 10001, read-only root FS, caps dropped, `/tmp` emptyDir. ConfigMap changes need `rollout restart`. Public images go into kind via `docker save --platform` + `kind load image-archive`; check nodes with `crictl inspecti <full name>`.
- **Fake shoppers** run all the time in namespace `loadgen` (Locust, `services/loadgen/locustfile.py`, day curve 4 → 40 users per 10-minute simulated day). Pause with `kubectl -n loadgen scale deploy/loadgen --replicas=0`. Stress tests: `WAIT_MIN=0 WAIT_MAX=0` (they hit the rate limiter unless it's lifted; restore from the file afterwards). Measured capacity ~1,150 rps, gateway CPU is the bottleneck.
- `kubectl logs -l …` needs `--tail=-1`. After a rollout, wait a few seconds before verifying (old pods serve during preStop). No `timeout` on macOS; no long `sleep`s (use until-loops).
- **Metrics (step 2.1):** every service uses the identical `app/metrics.py` (RED, route templates only, probes skipped, port 9102 via `METRICS_PORT`, never in a Service). kube-prometheus-stack **93.3.1** via Helm (release `kps`, ns `observability`, values in `k8s/observability/values.yaml`); PodMonitor + dashboard via `kubectl apply -k k8s/observability`. Grafana `localhost:8008` (anonymous view), Prometheus `localhost:8009`. Dashboard = `build_shopverse.py` → `shopverse.json` (never hand-edit the JSON). Query from the shell with the Prometheus HTTP API.
- **Logs (step 2.2):** every service uses the identical `app/logs.py`: `logs.setup("<service>")` + `logs.install(app)`. One JSON object per line; `request_id` on every line; forward `X-Request-ID` on every outgoing call. **Log messages are constant text; put variables in `extra={...}` fields.** The access-log message uses the ROUTE TEMPLATE (`GET /products/{product_id} -> 500`), never ids. Unhandled exceptions are caught by `logs.install` (logger `unhandled`, with request_id/trace_id, span marked ERROR) and answered with a plain 500. Never log secrets. Loki 7.6.0 (SingleBinary) + Alloy 1.16.0 (one Deployment, ns shop+loadgen) via k8s-up.sh; Loki labels are only namespace/pod/container/app/level (never ids). Query from the shell through Grafana's datasource proxy (`/api/datasources/proxy/uid/loki/...`).
- **Traces (step 2.3):** identical `app/tracing.py` ×3: `tracing.setup("<svc>", app, instrument=(...))` as the LAST middleware; every outgoing httpx2 call goes through `tracing.client_span()` (injects `traceparent`, records `error.type`). Tempo 1.24.4 via k8s-up.sh; OTLP endpoint in shop-config. Log lines carry `trace_id`. Query Tempo via Grafana's proxy (`/api/datasources/proxy/uid/tempo/...`). **k8s-up.sh installs observability BEFORE the shop.**
- Long inline heredoc scripts with `$$` or tricky quoting can trip the safety check: write them to a scratchpad file and run that.
- **Chaos (step 3.1):** Chaos Mesh 2.8.8 (ns `chaos`, values `chaos/chaos-mesh-values.yaml`), fenced: only namespaces annotated `chaos-mesh.org/inject: enabled` (just `shop`). Experiments live in `chaos/experiments/`; summarise with `python3 chaos/observe.py <start> <end>`. Always set `duration`, start with `mode: one`, leave a ~2 min cool-down between experiments, and delete experiment objects afterwards. Retry budgets must fit inside the caller's timeout.
- **Scenario runner (step 3.2):** `chaos/runner` (`python -m runner list|validate|run|history|cleanup`); answer key in MongoDB `sre_bench.ground_truth` (via port-forward 27018). Fixed vocabulary: fault_type ∈ {pod_crash, network_latency, network_partition, cpu_saturation, …}, root_cause_service ∈ {gateway, cart, catalog}. **The agent must never read `sre_bench` or chaos-mesh.org objects.** Steady-state checks use 30 s windows.
- **Bad deploys (step 3.3):** catalog good = `0.10`; bad releases (same code, `--build-arg BUILD_VARIANT`, built + loaded by k8s-up.sh) `0.10.1` memory-leak, `0.10.2` error-spike, `0.10.3` crash-on-start (cart 0.8, gateway 0.7). Hooks live in `services/catalog/app/pricing.py`: **names and comments on failing lines appear in tracebacks, so keep them neutral** (test guards it). Release = `set image` THEN annotate `kubernetes.io/change-cause`; fix = `rollout undo`. Runner scenarios `bad-deploy-catalog-{crash,errors,leak}` (fault_type `bad_deploy`). The agent must never get `pods/exec` (it would see `BUILD_VARIANT`).
- Tempo: blocks cut every 5 min / 50 MB, 1 Gi limit (it was OOMKilled at 512 Mi). A StatefulSet won't replace a crash-looping pod after a spec fix: delete the pod (forced rollback).
- Image tags are immutable: bump the version for every code change (k8s-up.sh checks images by name).
- Readiness only steers NEW connections; pooled keep-alive connections keep reaching not-ready pods (journal 010).
- Every Deployment gets readiness + liveness probes, CPU/memory requests + limits, and a `preStop` sleep (see journal 003).
- Images must be loaded into kind after building: `kind load docker-image <img>:<tag> --name pagerless`.
- Services with a dependency: `/health` = liveness (never checks dependencies), `/ready` = readiness (checks them). Fail fast with short timeouts → 503.
- Money is stored as integers of the smallest unit (`price_cents`).
- **Running the shop locally = Docker Compose** (`compose.yaml`, project `shopverse`, step 1.4): `docker compose up -d --build` starts mongo, redis, seed, catalog, cart, gateway in healthcheck order; only the gateway is public (`localhost:8006`); mongo and redis are published on `127.0.0.1` only, for the tests. `docker compose down` keeps data; `down -v` wipes it (the seed job refills the catalog). Volumes: `shop-mongo-data`, `shop-redis-data`. Services reach each other by service name (`mongo`, `redis`, `catalog`, `cart`). The old `scripts/dev-*.sh` are gone.
- Redis clients must use retry + backoff on connection errors; multi-step Redis logic that reads then writes must be atomic (Lua). Redis DBs: 0 carts, 1 rate limits, 14/15 tests.
- Service-to-service HTTP calls: short timeout, a specific "X unavailable" 503, and readiness never depends on soft dependencies.
- Ports on the Mac: **8000 is taken by modlab.server and 8080 by orderbook (both other projects, don't touch)**. Pagerless: catalog 8001, cart 8002, gateway 8005 (uvicorn); catalog 8003, cart 8004, gateway 8006 (containers).
- Timeouts shrink inward (gateway → cart 3 s > cart → catalog 2 s). The gateway's `/ready` never depends on upstreams; dependency health goes on `/status`.
- zsh: always quote URLs containing `?`; use shell functions, not variables, for commands.
- Service tests need `docker compose up -d mongo redis` and use their own databases (`catalog_test`, Redis 14/15), never the shop's data.
- Other projects' containers are running on this Mac (`orderbook-postgres`, `orderbook-pgadmin`): never touch them.
- Keep RAM in mind (16 GB Mac): low replica counts, short Prometheus/Loki retention.
- LLM access goes through the `LLMClient` interface (ADR-0003); never hard-code a provider.
- **Eval (step 4.4):** `cd chaos/runner && uv run python -m runner eval --runs N --seed S` (grader side; agent in a separate process, symptom alerts, fault 300 s, page +45 s, spacing 780 s); results in `sre_bench.agent_results` tagged with a 12-char hash of `prompts.py`; `eval-report`. **Never edit `pagerless/src` during an eval.** Prompt fixes must be general domain rules, never scenario hints (overfitting).
- **Investigation loop (step 4.3):** `pagerless/src/pagerless/agent/` (`python -m pagerless.agent "<symptom alert>"`, reports in git-ignored `pagerless/reports/`). Alerts describe SYMPTOMS only. The prompt may hold topology, method and distinguishing features, never scenario names or anything from the answer key (test guards it). Space live scenarios beyond the tools' look-back windows (≥ 15 min) or evidence from the previous run leaks in. Runner `--observe N` keeps a fault for the investigation.
- **Agent tools (step 4.2):** `pagerless/src/pagerless/tools/`; the agent authenticates as ServiceAccount `pagerless/pagerless-agent` (`k8s/pagerless/`, read-only in `shop` + nodes; no secrets, exec, writes, chaos-mesh.org). Tools: `get_pods`, `get_deploy_history`, `get_events` (Chaos Mesh events filtered), `query_metrics` (chaos queries/series dropped), `search_logs` (shop only). **Never add a generic kubectl/shell tool**; review every new tool for answer-key leaks (concept 19). Results are summaries capped at 6,000 chars by `shrink()`.
- **LLM (step 4.1):** `pagerless/` uv project, `src/pagerless/llm/` (`from pagerless.llm import from_env, Message, ToolSpec`). Provider = **Gemini free tier over REST** (ADR-0018), key `GEMINI_API_KEY` in the repo-root `.env` (git-ignored, mode 600; never print it, never put it in a URL). `GEMINI_MODELS` is a fallback chain (default flash-lite → 3.8-flash → 3.5-flash). **Free quota ≈ 20 requests/day per model**: tests use `MockClient` / httpx2 MockTransport; live calls only on purpose (`PAGERLESS_LIVE_LLM=1`). Paid tier/Ollama for evals is the user's decision.
- Never commit secrets; use `.env` (git-ignored) and Kubernetes Secrets. **Before every commit run `./scripts/check-secrets.sh`** (must exit 0; exit 1 = live password staged, exit 2 = couldn't check). Never write ad-hoc inline leak checks in zsh.
