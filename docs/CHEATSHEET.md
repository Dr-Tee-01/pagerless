# Command Cheatsheet

Every command we use, grouped by tool. Each line says what it does. New commands get added as we use them.

## Machine check (step 000)
```bash
sysctl -n hw.memsize            # total RAM in bytes (÷ 1073741824 = GB)
sysctl -n hw.ncpu               # number of CPU cores
command -v kind                 # is a tool installed? prints its path if yes
```

## Homebrew (step 0.1)
```bash
brew install kind helm k9s uv   # install several tools at once
brew list                       # what's installed
brew upgrade <tool>             # update one tool
brew info <tool>                # version, description, dependencies
```

## git (step 0.1)
```bash
git init -b main                # create a new repo whose first branch is "main"
git status                      # what's changed / untracked / staged
git add .                       # stage everything (respects .gitignore)
git commit -m "message"         # save a snapshot with a message
git log --oneline               # history, one line per commit
git check-ignore -v <file>      # why is this file ignored? (which .gitignore rule)
git rev-parse --show-toplevel   # am I inside a repo? prints its root folder

# identity (once per machine)
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
git commit --amend --reset-author --no-edit   # rewrite LAST commit with new identity (only if not pushed!)
git log --format='%h %an <%ae> %s'            # history with author name + email

# branches
git switch -c step/0.2-docker   # create a new branch and switch to it
git branch                      # list branches (* = current)
git switch main                 # go back to main
```

## Docker (step 0.1+)
```bash
docker info                     # is the engine running? CPUs, memory limit, OS (shows "OrbStack")
docker info --format '{{.MemTotal}}'   # just the memory available to containers (bytes)

# build
docker build -t pagerless/hello:0.1 .            # build an image from ./Dockerfile, tag it name:version
docker build --progress=plain -t … .             # show every step's output (see CACHED vs rebuilt)
docker images pagerless/hello                    # list images + size
docker history pagerless/hello:0.1               # layers and the size each one adds

# run
docker run -d --name hello -p 8000:8000 pagerless/hello:0.1   # -d background, -p HOST:CONTAINER
docker run -d --name hello -e GREETING=namaste …              # pass an environment variable
docker run … <image> uvicorn app.main:app --host 127.0.0.1    # override the image's CMD

# inspect
docker ps                                         # running containers (+ health, ports)
docker ps -a                                      # include stopped ones (shows exit codes)
docker logs hello                                 # the app's output (-f to follow live)
docker exec hello sh -c 'whoami'                  # run a command inside a running container
docker exec -it hello sh                          # interactive shell inside
docker inspect hello --format '{{.State.ExitCode}} {{.State.OOMKilled}}'

# stop / clean up
docker kill hello                                 # SIGKILL → exit code 137
docker stop hello                                 # SIGTERM, then SIGKILL after 10 s (graceful)
docker rm -f hello                                # remove (force-stops if running)
```

## Ports & processes on the Mac (step 0.2)
```bash
lsof -nP -iTCP:8080 -sTCP:LISTEN   # which process is listening on port 8080?
curl -s -w ' [HTTP %{http_code}]' localhost:8000/health   # print body + status code
```

## kind (step 0.3)
```bash
kind create cluster --config k8s/kind-cluster.yaml   # create the 3-node cluster "pagerless" (~1 min)
kind get clusters                                    # list kind clusters
kind load docker-image pagerless/hello:0.2 --name pagerless   # copy a local image into every node
kind delete cluster --name pagerless                 # destroy it (frees ~1.2 GB RAM); recreate any time
```

## kubectl (step 0.3)
```bash
# where am I / versions
command -v kubectl                      # should be /opt/homebrew/bin/kubectl (ADR-0005)
kubectl version                         # client vs server (must be within ±1 minor)
kubectl config current-context          # which cluster kubectl talks to (kind-pagerless)

# look around
kubectl get nodes -o wide               # the cluster's computers
kubectl get pods -A                     # every pod in every namespace
kubectl -n playground get deploy,rs,pods,svc -o wide   # the whole chain for one app
kubectl -n playground get pods -l app=hello            # filter by label
kubectl -n playground describe pod <pod>               # details + Events (why is it stuck?)
kubectl -n playground get events --sort-by=.lastTimestamp   # what happened, in order
kubectl -n playground logs <pod>                       # the app's output
kubectl -n playground get endpointslices -l kubernetes.io/service-name=hello   # pods behind a Service

# change things
kubectl apply -f k8s/playground/hello.yaml             # send desired state (create or update)
kubectl -n playground delete pod <pod>                 # kill one copy (it comes back)
kubectl -n playground scale deployment hello --replicas=5
kubectl -n playground set image deployment/hello hello=pagerless/hello:0.2   # change version

# rollouts
kubectl -n playground rollout status deployment/hello  # wait until the update finishes
kubectl -n playground rollout restart deployment/hello # replace all pods, one by one
kubectl -n playground rollout history deployment/hello # list revisions
kubectl -n playground rollout undo deployment/hello    # roll back to the previous revision

# run things inside the cluster
kubectl -n playground exec <pod> -- python -c "..."    # run a command in a pod
kubectl -n playground run tester --image=pagerless/hello:0.2 --restart=Never --command -- sleep 3600
kubectl -n playground cp ./script.py tester:/tmp/script.py   # copy a file into a pod
kubectl -n playground port-forward svc/hello 8000:80   # reach the Service from the Mac at localhost:8000
```

## Memory check
```bash
docker stats --no-stream --format '{{.Name}}  {{.MemUsage}}' $(docker ps --filter name=pagerless -q)
```

## Before every commit (step 2.1)
```bash
git add . && ./scripts/check-secrets.sh && git commit -m "…"   # blocks if a live cluster password is staged
```

## Helm (step 2.1)
```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm search repo prometheus-community/kube-prometheus-stack --versions | head   # available versions
helm upgrade --install kps prometheus-community/kube-prometheus-stack --version 93.3.1 \
  -n observability -f k8s/observability/values.yaml --wait --timeout 15m       # install or upgrade
helm list -A                          # releases in every namespace
helm get values kps -n observability  # what we set
helm history kps -n observability     # revisions
helm rollback kps 1 -n observability  # back to revision 1
helm uninstall kps -n observability
```

## Observability URLs (step 2.1)
- Grafana dashboard: http://localhost:8008/d/shopverse (view without login). Admin password: `kubectl -n observability get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d`
- Prometheus: http://localhost:8009 (Graph tab for PromQL; Status → Targets)
- Edit the dashboard: change `k8s/observability/dashboards/build_shopverse.py`, then `python3 k8s/observability/dashboards/build_shopverse.py && kubectl apply -k k8s/observability`

## MongoDB (step 1.1)
```bash
docker compose up -d mongo               # start just MongoDB (step 1.4 replaced scripts/dev-mongo.sh)
docker compose exec mongo mongosh shop   # interactive Mongo shell on the "shop" database
# (in steps 1.1-1.3 the container was called shop-mongo; under Compose it's the service "mongo")

# one-off queries from the Mac
docker exec shop-mongo mongosh shop --quiet --eval 'db.products.countDocuments()'
docker exec shop-mongo mongosh shop --quiet --eval 'printjson(db.products.findOne())'
docker exec shop-mongo mongosh shop --quiet --eval 'db.products.getIndexes()'
docker exec shop-mongo mongosh shop --quiet --eval 'printjson(db.products.stats().totalIndexSize)'
```
Inside `mongosh`:
```js
db.products.find({category: "books"}).sort({price_cents: 1}).limit(5)
db.products.find({$text: {$search: "kettle"}})
db.products.find({category: "books"}).explain("executionStats")   // IXSCAN or COLLSCAN? docs examined?
db.products.find({...}).hint({$natural: 1})                       // force a collection scan (for comparison)
db.products.aggregate([{$group: {_id: "$category", n: {$sum: 1}}}])
db.products.createIndex({stock: 1})                               // add an index
db.products.dropIndex("stock_1")                                  // remove it
```

## catalog service (step 1.1)
```bash
cd services/catalog
uv run python -m app.seed --count 5000   # reset + insert fake products + create indexes
uv run uvicorn app.main:app --port 8001  # run locally (needs dev Mongo)
uv run pytest -q                         # integration tests (needs dev Mongo; uses catalog_test DB)
curl 'localhost:8001/products?category=books&max_price=30000&limit=5'
curl 'localhost:8001/products?q=headphones'
curl localhost:8001/categories
docker build -t pagerless/catalog:0.1 .
docker run -d --name catalog --network shop-net -p 8003:8000 -e MONGO_URL=mongodb://shop-mongo:27017 pagerless/catalog:0.1
```

## gateway service (step 1.3)
```bash
cd services/gateway
uv run pytest -q                                          # needs dev Redis (uses db 14)
uv run uvicorn app.main:app --port 8005                   # needs catalog :8001 + cart :8002
curl localhost:8005/status                                # which dependency is broken?
curl 'localhost:8005/api/products?q=yoga&limit=3'         # ALWAYS quote URLs with ? in zsh
curl -i localhost:8005/api/cart -H 'X-User-Id: priya'     # -i shows X-RateLimit-* and X-Request-ID headers
curl -X POST localhost:8005/api/cart/items -H 'X-User-Id: priya' -H 'content-type: application/json' -d '{"product_id":"<id>"}'
RATE_LIMIT_CAPACITY=5 RATE_LIMIT_REFILL_PER_SEC=1 uv run uvicorn app.main:app --port 8005   # stricter limits for demos
docker exec shop-redis redis-cli -n 1 --scan --pattern 'ratelimit:*'    # the buckets (db 1)
docker exec shop-redis redis-cli -n 1 HGETALL ratelimit:user:priya      # tokens + last refill time
```

## ShopVerse on Kubernetes (step 1.5)
```bash
./scripts/k8s-up.sh                        # cluster + images + secrets + shop, from nothing (~1 min); safe to rerun
open http://localhost:8007/status          # the Kubernetes shop's front door
kubectl apply -k k8s/shop                  # apply every manifest in k8s/shop (Kustomize)
kubectl diff -k k8s/shop                   # files vs cluster
kubectl -n shop get pods -o wide           # which node each pod is on
kubectl -n shop get pvc                    # the databases' disks
kubectl -n shop logs job/seed --all-pods=true
kubectl -n shop rollout restart deployment/gateway   # needed after ConfigMap changes
./scripts/k8s-secrets.sh                   # create DB passwords if missing (never printed)
kubectl -n shop get secret mongo-credentials -o jsonpath='{.data}'   # keys (values are base64!)
kubectl -n shop exec mongo-0 -- sh -c 'mongosh -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin shop'
kubectl -n shop exec -it redis-0 -- sh -c 'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning'
```

## Nodes (step 1.5)
```bash
kubectl cordon <node>                       # no NEW pods here
kubectl drain <node> --ignore-daemonsets --delete-emptydir-data   # move everything off
kubectl uncordon <node>                     # back in service
kubectl get pv <pv> -o jsonpath='{.spec.nodeAffinity}'            # which node a disk is pinned to
kubectl get events -n shop --field-selector involvedObject.name=mongo-0   # why is it Pending?
```

## Images in kind (step 1.5)
```bash
kind load docker-image pagerless/cart:0.1 --name pagerless --nodes pagerless-worker,pagerless-worker2
docker save --platform linux/arm64 mongo:8.0 -o mongo.tar && kind load image-archive mongo.tar --name pagerless   # public multi-platform images
docker exec pagerless-worker crictl inspecti docker.io/library/mongo:8.0   # exit 0 = present, 1 = missing (full name!)
docker exec pagerless-worker crictl images                                  # list (NOT 'crictl images -q <name>' as a check)
```

## Load generator (step 1.6)
```bash
# in the cluster (always-on shoppers, day-shaped)
kubectl apply -k k8s/loadgen
kubectl -n loadgen logs deploy/loadgen --tail=-1 | grep summary      # one line per 30 s
kubectl -n loadgen port-forward deploy/loadgen 8089:8089             # live charts at http://localhost:8089
kubectl -n loadgen scale deploy/loadgen --replicas=0                 # pause shoppers (1 to resume)

# from the Mac (services/loadgen)
uv run locust -H http://localhost:8007                               # web UI at :8089
LOAD_SHAPE=constant USERS=10 uv run locust -H http://localhost:8007 --headless --run-time 40s --only-summary --csv /tmp/x
LOAD_SHAPE=constant USERS=20 WAIT_MIN=0 WAIT_MAX=0 uv run locust ...  # STRESS test (no think time)
# careful: stress through the gateway mostly measures the rate limiter (429s)

# is a container hitting its CPU limit?
kubectl -n shop exec <pod> -- cat /sys/fs/cgroup/cpu.stat           # nr_throttled growing = yes
```
`kubectl logs -l app=X` shows only the **last 10 lines per pod**: add `--tail=-1`.

## Scenario runner (step 3.2): run from chaos/runner
```bash
uv run python -m runner list                       # scenarios + their correct answers
uv run python -m runner validate                   # server dry-run of every manifest
uv run python -m runner run partition-catalog-mongo   # one run, recorded in sre_bench.ground_truth
uv run python -m runner run --random --count 3 --cooldown 90
uv run python -m runner history --n 10             # the answer key
uv run python -m runner cleanup                    # remove leftover chaos objects
```

## Simulating failures (step 1.3)
```bash
kill -STOP <pid>    # FREEZE a process: still listening, never answers (→ timeouts / 504)
kill -CONT <pid>    # unfreeze it
lsof -nP -t -iTCP:8001 -sTCP:LISTEN   # PID of whatever listens on port 8001
docker pause shop-redis / docker unpause shop-redis   # the same freeze, for a container
```

## Docker Compose (step 1.4), run from the repo root
```bash
docker compose up -d --build        # start the whole shop (rebuilds images whose code changed)
docker compose up -d mongo redis    # just the databases (enough for the service tests)
docker compose ps                   # status + health of every service
docker compose ps -a                # include finished jobs (seed: Exited (0))
docker compose logs -f cart         # follow one service's logs (--no-log-prefix for clean output)
docker compose exec mongo mongosh shop          # a shell inside a running service
docker compose exec redis redis-cli
docker compose restart catalog      # restart one service
docker compose stop redis / docker compose start redis
docker compose up -d --build cart   # rebuild + recreate just one service
RATE_LIMIT_CAPACITY=3 docker compose up -d      # override a ${VAR:-default}: only gateway recreated
docker compose config               # the fully resolved file (check substitutions)
docker compose down                 # remove containers + network, KEEP data
docker compose down -v              # ...and DELETE the data volumes (fresh shop on next up)
docker inspect shopverse-catalog-1 --format '{{.RestartCount}} {{.State.Health.Status}}'
```
Shop URL: `http://localhost:8006/api/...` (gateway). Nothing else is reachable except mongo/redis on 127.0.0.1.

## Docker volumes & networks (step 1.1)
```bash
docker volume ls                          # list volumes
docker volume inspect shop-mongo-data     # details (where the data lives)
docker network create shop-net            # a network where containers find each other by name
docker network connect shop-net shop-mongo   # attach a running container
docker network inspect shop-net --format '{{range .Containers}}{{.Name}} {{end}}'   # who's on it
docker exec catalog getent hosts shop-mongo  # how a name resolves inside a container
```

## Redis (step 1.2)
```bash
docker compose up -d redis               # start just Redis (step 1.4 replaced scripts/dev-redis.sh)
docker compose exec redis redis-cli      # interactive Redis shell
R(){ docker compose exec redis redis-cli "$@"; }   # zsh-friendly shortcut (a variable won't work)

R PING                                   # PONG = alive
R INFO server | grep redis_version
R CONFIG GET maxmemory-policy
R --scan --pattern 'cart:*'              # list keys safely (never KEYS * in production)
R TYPE cart:tirth:qty                    # hash / string / list / set / zset
R HGETALL cart:tirth:qty                 # every field of a hash
R HGET cart:tirth:products <product_id>
R TTL cart:tirth:qty                     # seconds left (-1 no TTL, -2 no key)
R EXPIRE key 30                          # set a TTL
R SET k v EX 30 / R GET k / R INCR n / R DEL k
R -n 15 FLUSHDB                          # empty database 15 (the tests' DB) only
docker exec shop-redis ls /data/appendonlydir   # the AOF persistence files
```

## cart service (step 1.2)
```bash
cd services/cart
uv run pytest -q                                          # needs dev Redis
CATALOG_URL=http://localhost:8001 uv run uvicorn app.main:app --port 8002
CART_TTL_SECONDS=6 uv run uvicorn app.main:app --port 8002   # short timer for demos
curl localhost:8002/carts/tirth
curl -X POST localhost:8002/carts/tirth/items -H 'content-type: application/json' -d '{"product_id":"<id>","quantity":2}'
curl -X PUT  localhost:8002/carts/tirth/items/<id> -H 'content-type: application/json' -d '{"quantity":0}'
curl -X DELETE localhost:8002/carts/tirth
docker run -d --name cart --network shop-net -p 8004:8000 \
  -e REDIS_URL=redis://shop-redis:6379/0 -e CATALOG_URL=http://catalog:8000 pagerless/cart:0.1
```

## Kafka
*(added in step 5.1)*

## Knowledge base (step 7.2) and live view (step 7.3): from `pagerless/` (needs `docker compose up -d mongo redis`)
```bash
uv run python -m pagerless.kb index                                   # (re)embed changed runbook sections
uv run python -m pagerless.kb search "cart 503 Timeout connecting to redis"
uv run python -m pagerless.kb add-report reports/<file>.json          # remember a past investigation (unverified)
uv run python -m pagerless.tools search_knowledge '{"query": "pods restarting exit 137"}'
uv run python -m pagerless.ui                                         # live page: http://127.0.0.1:8012
uv run python -m pagerless.agent --live "gateway 5xx error rate above 5% for the last minute"
uv run python -m pagerless.ui replay reports/<file>.json              # re-publish a saved investigation (no quota)
curl -s -N localhost:8012/events                                      # the raw SSE stream
docker compose exec redis redis-cli -n 3 SUBSCRIBE pagerless:live     # watch the pub/sub channel
caffeinate -i <command>                                               # keep the Mac awake while a long eval runs (plug it in)
```

## Trace tools (step 7.1): from `pagerless/`
```bash
uv run python -m pagerless.tools get_traces '{"service": "cart"}'                                   # failing traces: error path, deepest failing span
uv run python -m pagerless.tools get_traces '{"service": "gateway", "errors_only": false, "min_duration_ms": 1000}'   # slow ones
uv run python -m pagerless.tools get_service_graph '{"minutes": 10}'                                # edges: calls, errors, latency
curl -s -G 'http://localhost:8008/api/datasources/proxy/uid/tempo/api/search' --data-urlencode 'q={ resource.service.name = "cart" && status = error }' --data-urlencode "start=<unix>" --data-urlencode "end=<unix>"   # TraceQL
curl -s 'http://localhost:8008/api/datasources/proxy/uid/tempo/api/traces/<id>?start=<unix>&end=<unix>'   # ALWAYS time-bounded (unbounded lookups OOMKilled Tempo)
kubectl -n observability exec tempo-0 -- cat /sys/fs/cgroup/memory.current   # Tempo memory now (bytes)
```

## Correlator (step 6.4): from `pagerless/` (needs `docker compose up -d redis`)
```bash
uv run python -m pagerless.correlator run --from 2026-11-18T16:00 --to 2026-11-18T16:45                 # all detectors → incidents + suspects
uv run python -m pagerless.correlator run --from <A> --to <B> --out /tmp/inc.json && (cd ../chaos/runner && uv run python -m runner incident-eval /tmp/inc.json)
docker compose exec redis redis-cli -n 2 --scan --pattern 'pagerless:corr:*'                             # the correlator's keys (sorted sets per incident)
kubectl -n observability logs loki-0 -c loki --since=5m | grep -i level=error                            # why a Loki query failed (series limit, gRPC size)
```

## Log patterns (step 6.3): from `pagerless/`
```bash
uv run python -m pagerless.detectors logs --test 2026-11-18T16:30/2026-11-18T16:45 --train-minutes 60   # new / spiking patterns
uv run python -m pagerless.detectors logs --test <A>/<B> --out /tmp/logs.json && (cd ../chaos/runner && uv run python -m runner detect-eval /tmp/logs.json)
curl -s -G 'http://localhost:8008/api/datasources/proxy/uid/loki/loki/api/v1/query_range' --data-urlencode 'query=sum by (app, level, msg) (count_over_time({namespace="shop"} | json | __error__="" | msg != "" [1m]))' --data-urlencode "start=<ns>" --data-urlencode "end=<ns>" --data-urlencode step=60s   # pattern counts per minute, server-side
kubectl -n shop scale statefulset/redis --replicas=0     # 💥 Redis down: cart logs "Connection refused" (scale back to 1 after!)
```

## Isolation Forest (step 6.2)
```bash
cd pagerless && uv run python -m pagerless.detectors iforest --train 2026-11-17T13:00/2026-11-18T03:00 --test 2026-11-18T08:30/2026-11-18T12:30 --out /tmp/alerts.json
cd chaos/runner && uv run python -m runner detect-eval /tmp/alerts.json     # precision, recall by fault type, MTTD (grader side)
uv run --with pymongo python <grader-script.py>                            # a one-off grader script from pagerless/ (the agent env has no Mongo driver, by design)
```
Report the held-out number; choose thresholds on a separate validation window.

## Baseline detector (step 6.1): from `pagerless/`
```bash
uv run python -m pagerless.detectors backtest --from 2026-11-18T13:00 --to 2026-11-18T15:20   # replay history as if live (UTC), vs static lines
uv run python -m pagerless.detectors backtest --minutes 60 --signal gateway_p95 --static gateway_p95=0.05
uv run python -m pagerless.detectors watch                                  # live: newest point every 30 s, prints 🚨 / ✅
pmset -g log | grep -E "Sleep  |Wake  |BatteryHealth" | tail                 # did the Mac sleep / run out of battery?
docker exec pagerless-worker2 cat /proc/loadavg                             # node load (1, 5, 15 min)
docker exec pagerless-worker2 sh -c 'top -b -n 2 -d 2 | tail -20'          # LIVE CPU per process (ps shows lifetime averages)
```

## Telemetry pipeline (step 5.3)
```bash
./scripts/telemetry-replay.sh telemetry.logs 60 | python3 scripts/telemetry_summary.py --since-minutes 60   # replay the last hour; keep lines whose OWN time is in it
./scripts/telemetry-replay.sh telemetry.metrics 5 2>/dev/null | head -1                       # one raw OTLP JSON message
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-get-offsets.sh --bootstrap-server $BOOTSTRAP --topic telemetry.logs'   # newest offset per partition
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-get-offsets.sh --bootstrap-server $BOOTSTRAP --topic telemetry.logs --time <epoch-ms>'   # offset AT a time (the time index)
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-consumer-groups.sh --bootstrap-server $BOOTSTRAP --group <g> --topic <t> --reset-offsets --to-datetime 2026-11-18T12:00:00.000Z --execute'   # seek a group by time
helm template alloy grafana/alloy --version 1.16.0 -n observability -f k8s/observability/alloy-values.yaml --show-only templates/configmap.yaml   # the rendered Alloy config
docker run --rm -v <dir>:/cfg grafana/alloy:v1.22.0 validate /cfg/config.alloy          # check an Alloy config before deploying it
kubectl get --raw "/api/v1/namespaces/observability/pods/<alloy-pod>:12345/proxy/metrics" | grep loki_process_dropped_lines_total   # Alloy's own metrics (chaos events dropped)
kubectl -n kafka exec pagerless-dual-0 -- sh -c 'du -sh /var/lib/kafka/*/*/telemetry.*'   # disk per partition
```
Alloy reloads its config in place (config-reloader sidecar); the ConfigMap reaches the pod within ~1 min. A resources change restarts the pod.

## App events (step 5.2)
```bash
curl -s -X POST localhost:8007/api/checkout -H "X-User-Id: priya" -H "Idempotency-Key: $(uuidgen)"   # checkout (needs a full cart); same key again → same order, 200
curl -s localhost:8007/api/orders/<order_id> -H "X-User-Id: priya"            # status: placed → paid / payment_failed
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-consumer-groups.sh --bootstrap-server $BOOTSTRAP --describe --group payment'   # lag of a consumer group
kubectl -n shop scale deploy/payment --replicas=0      # then, with no member running:
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-consumer-groups.sh --bootstrap-server $BOOTSTRAP --group payment --topic orders --reset-offsets --to-earliest --execute'   # REPLAY everything
kubectl -n shop exec mongo-0 -- sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --eval "<js>"'   # query Mongo; the password stays inside the pod
docker compose up -d mongo kafka && (cd services/orders && uv run pytest -q)   # orders tests need local Kafka; `docker compose stop kafka` after (RAM)
```
Prometheus: `sum by (result) (payments_total)` (duplicate = recognised, not charged), `sum by (outcome) (notifications_total)`, `sum by (group) (events_consumer_lag)`, `events_consumed_total{outcome="dead_letter"}`.

## Kafka (step 5.1): tools run in the `kafka-client` pod (never in the broker)
```bash
helm upgrade --install strimzi strimzi/strimzi-kafka-operator --version 1.3.1 -n kafka -f k8s/kafka/strimzi-values.yaml --wait   # the operator (k8s-up.sh does this)
kubectl apply -k k8s/kafka && kubectl -n kafka wait kafka/pagerless --for=condition=Ready --timeout=600s   # Kafka + demo topic + client pod
kubectl -n kafka get kafka,kafkanodepool,kafkatopic                        # the custom resources
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-topics.sh --bootstrap-server $BOOTSTRAP --describe --topic demo'   # partitions, leaders
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-get-offsets.sh --bootstrap-server $BOOTSTRAP --topic demo'       # newest offset per partition
echo "order-1:hello" | kubectl -n kafka exec -i kafka-client -- sh -c 'bin/kafka-console-producer.sh --bootstrap-server $BOOTSTRAP --topic demo --reader-property parse.key=true --reader-property key.separator=:'   # key:value
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-console-consumer.sh --bootstrap-server $BOOTSTRAP --topic demo --group g1 --from-beginning --max-messages 12 --formatter-property print.partition=true --formatter-property print.offset=true --formatter-property print.key=true'
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-consumer-groups.sh --bootstrap-server $BOOTSTRAP --describe --group g1'                    # CURRENT-OFFSET, LOG-END-OFFSET, LAG
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-consumer-groups.sh --bootstrap-server $BOOTSTRAP --describe --group g1 --members --verbose'  # who owns which partition
kubectl -n kafka exec pagerless-dual-0 -- cat /sys/fs/cgroup/memory.peak   # a container's peak memory (bytes)
```

## Crash lines (fix 2026-11-18): via Grafana's Loki proxy
```bash
curl -s -G 'http://localhost:8008/api/datasources/proxy/uid/loki/loki/api/v1/query_range' --data-urlencode 'query={namespace="shop", app="catalog"} | json | logger="unhandled"' --data-urlencode 'start=<RFC3339>' --data-urlencode 'end=<RFC3339>'   # crash lines, each with request_id + trace_id
curl -s 'http://localhost:8008/api/datasources/proxy/uid/tempo/api/traces/<trace_id>'   # the crash's trace: span status ERROR + exception event
```

## Eval (step 4.4): from `chaos/runner`
```bash
uv run python -m runner eval --runs 1 --seed 1          # one round (~6 min): check the harness
uv run python -m runner eval --runs 10 --seed 2         # 10 runs (~3.2 h): fault 300 s, page at +45 s, 780 s spacing
uv run python -m runner eval-report                     # accuracy from sre_bench.agent_results
uv run python -m runner eval-report --prompt f1438af0d1e5   # one prompt version only
shasum -a 256 pagerless/src/pagerless/agent/prompts.py | cut -c1-12   # the prompt version (from the repo root)
```
Don't edit `pagerless/src` while an eval runs: each run starts the agent fresh from disk.

Run (or re-run) an eval on an exact commit, away from uncommitted edits:
```bash
git worktree add --detach <scratchpad>/wt-eval 952d7c2        # a second, clean checkout of one commit (from the repo root)
ln -s "$PWD/.env" <scratchpad>/wt-eval/.env                   # the agent's settings, without copying the key
cd <scratchpad>/wt-eval/chaos/runner && PYTHONPATH=$PWD uv run python -u <script.py>   # a script outside the project needs the project on PYTHONPATH
git worktree remove --force <scratchpad>/wt-eval              # afterwards (from the repo root; --force: it holds an untracked .venv and the .env link)
```

## Investigation loop (step 4.3)
```bash
cd chaos/runner && uv run python -m runner run partition-catalog-mongo --jitter 0 --observe 240   # a fault that lasts
cd pagerless && uv run python -m pagerless.agent "gateway 5xx error rate above 5% for the last minute"
uv run python -m pagerless.agent --max-steps 6 "gateway p95 latency above 1 s for the last 2 minutes"
ls pagerless/reports/                                            # full trails (steps, tokens, report)
```
LogQL group-by with ids normalised: `sum by (msg) (count_over_time({app="gateway"} | json | label_format msg=`{{ regexReplaceAll "[0-9a-f]{24}" .msg "<id>" }}` [15m]))`

## Agent identity & tools (step 4.2)
```bash
kubectl apply -k k8s/pagerless                                   # ServiceAccount + read-only RBAC (k8s-up.sh does it)
kubectl auth can-i list pods -n shop --as=system:serviceaccount:pagerless:pagerless-agent      # yes
kubectl auth can-i get secrets -n shop --as=system:serviceaccount:pagerless:pagerless-agent    # no
kubectl auth can-i --list -n shop --as=system:serviceaccount:pagerless:pagerless-agent         # everything it may do
kubectl -n pagerless create token pagerless-agent --duration=1h  # a short-lived token (NEVER print/commit it)
kubectl -n shop get events --field-selector 'involvedObject.apiVersion!=chaos-mesh.org/v1alpha1'
cd pagerless && uv run python -m pagerless.tools list            # the 5 tools
uv run python -m pagerless.tools get_deploy_history '{"service": "catalog"}'
uv run python -m pagerless.tools query_metrics '{"promql": "sum by (app) (rate(http_requests_total{namespace=\"shop\"}[1m]))", "minutes": 10}'
uv run python -m pagerless.tools search_logs '{"service": "catalog", "level": "ERROR", "minutes": 60}'
```

## LLM client (step 4.1): from `pagerless/`
```bash
uv run python -m pagerless.llm ask "What is CrashLoopBackOff?"   # text + tokens + latency (spends 1 free request)
uv run python -m pagerless.llm tools                             # tool-calling loop on canned data (~3 requests)
uv run python -m pagerless.llm json                              # structured diagnosis (1 request)
uv run pytest -q                                                 # offline tests (fake network, no quota)
PAGERLESS_LIVE_LLM=1 uv run pytest -q -k live                    # one real call
GEMINI_MODELS=gemini-3.8-flash uv run python -m pagerless.llm ask "hi"   # force one model (no fallback)
git check-ignore -v .env                                         # prove .env is ignored
git status --short --ignored .env                                # "!! .env" = ignored
```
Gemini REST: `POST https://generativelanguage.googleapis.com/v1beta/models/<model>:generateContent` with header `x-goog-api-key` (never the URL); `GET …/v1beta/models` lists models. 429 body → `details[].quotaId`, `retryDelay`.

## Rollouts & rollbacks / bad deploys (step 3.3)
```bash
kubectl -n shop set image deploy/catalog catalog=pagerless/catalog:0.9.2          # release (creates a new ReplicaSet)
kubectl -n shop annotate deploy/catalog kubernetes.io/change-cause="release 0.9.2" --overwrite   # AFTER set image
kubectl -n shop rollout status deploy/catalog --timeout=60s     # wait; exit 1 = stuck (e.g. crash-on-start)
kubectl -n shop rollout history deploy/catalog                  # REVISION + CHANGE-CAUSE
kubectl -n shop rollout undo deploy/catalog                     # back one revision (becomes the newest revision)
kubectl -n shop rollout undo deploy/catalog --to-revision=5     # back to a specific revision
kubectl -n shop get rs -l app=catalog                           # one ReplicaSet per pod template
kubectl -n shop get deploy catalog -o jsonpath='{range .status.conditions[*]}{.type}={.status} ({.reason}){"\n"}{end}'
kubectl -n shop logs <pod> --previous                           # why the LAST container died (crash loops)
kubectl -n shop get pods -l app=catalog -o jsonpath='{range .items[*]}{.metadata.name} {.status.containerStatuses[0].lastState.terminated.reason} {.status.containerStatuses[0].lastState.terminated.exitCode}{"\n"}{end}'
#   OOMKilled 137 = killed by the kernel for passing the memory limit
docker build --build-arg BUILD_VARIANT=error-spike -t pagerless/catalog:0.9.2 services/catalog   # a bad release (k8s-up.sh does this)
# Bad releases: 0.9.1 memory-leak · 0.9.2 error-spike · 0.9.3 crash-on-start (good: 0.9)
```
Runner (from `chaos/runner`): `uv run python -m runner run bad-deploy-catalog-errors` (also `-crash`, `-leak`); `validate` checks the images are on every worker; `cleanup` rolls back a Deployment left on a bad release.

StatefulSet stuck on a crash-looping pod after you fixed its spec (**forced rollback**):
```bash
kubectl -n observability get sts tempo -o jsonpath='{.status.currentRevision} {.status.updateRevision}'   # differ = stuck
kubectl -n observability delete pod tempo-0                     # recreated from the new revision
kubectl -n observability scale sts/tempo --replicas=0           # stop it (e.g. to move files on its volume)
```

## Chaos Mesh (step 3.1)
```bash
kubectl apply -f chaos/experiments/02-delay-catalog.yaml        # start an experiment
kubectl -n shop get podchaos,networkchaos,stresschaos           # what's running
kubectl -n shop get networkchaos delay-catalog -o jsonpath='{range .status.conditions[*]}{.type}={.status} {end}'
#   Selected / AllInjected / AllRecovered / Paused
kubectl -n shop get networkchaos delay-catalog -o jsonpath='{.status.experiment.desiredPhase}'   # Run → Stop when duration ends
kubectl -n shop annotate networkchaos delay-catalog experiment.chaos-mesh.org/pause=true          # pause (remove to resume)
kubectl -n shop delete networkchaos delay-catalog               # stop now / clean up
kubectl get podchaos,networkchaos,stresschaos -A                # leftovers anywhere?
kubectl get ns shop -o jsonpath='{.metadata.annotations}'       # the fence annotation
python3 chaos/observe.py <start_unix> <end_unix>                # peak vs baseline of key signals
kubectl -n loadgen set env deploy/loadgen LOAD_SHAPE=constant USERS=30   # steady load for experiments
kubectl -n loadgen set env deploy/loadgen USERS- && kubectl apply -k k8s/loadgen   # back to the day curve
```
Experiment files: `01-pod-kill-catalog`, `02-delay-catalog`, `03-partition-cart-redis`, `04-cpu-stress-gateway`, `99-fence-test-grafana` (must select nothing). Leave a **cool-down** of a couple of minutes between experiments.

## PromQL (step 2.1)
```promql
sum by (app) (rate(http_requests_total[1m]))                                    # requests/s per service
sum by (app, status) (rate(http_requests_total{status=~"5.."}[1m]))              # 5xx/s
100 * sum(rate(http_requests_total{app="gateway",status=~"5.."}[5m])) / sum(rate(http_requests_total{app="gateway"}[5m])) or vector(0)
histogram_quantile(0.95, sum by (le, app) (rate(http_request_duration_seconds_bucket[5m]))) * 1000   # p95 ms
sum by (upstream, outcome) (rate(upstream_requests_total[1m]))                  # gateway → catalog/cart
sum by (outcome) (rate(ratelimit_decisions_total[1m]))                          # allowed / limited / fail_open
sum by (app, dependency) (rate(dependency_errors_total[1m]))                    # mongo / redis / catalog failures
100 * sum by (pod) (rate(container_cpu_cfs_throttled_periods_total{namespace="shop",container!=""}[1m]))
    / sum by (pod) (rate(container_cpu_cfs_periods_total{namespace="shop",container!=""}[1m]))       # CPU throttled %
sum by (pod) (kube_pod_container_status_restarts_total{namespace="shop"})       # restarts
up{namespace="shop"} == 0                                                        # targets Prometheus can't scrape
count(http_requests_total)                                                       # cardinality check
```
From the terminal: `curl -s 'localhost:8009/api/v1/query' --data-urlencode 'query=<PromQL>'`

## Traces / TraceQL (step 2.3): ShopVerse dashboard → Traces row (paste a trace_id), or Tempo's API
```traceql
{resource.service.name = "catalog"}                                    # traces touching catalog
{status = error}                                                        # traces with a failed span
{duration > 100ms}                                                      # slow spans
{span.db.system = "mongodb" && duration > 10ms}                         # slow MongoDB calls
{kind = client && status = error} | select(span.peer.service, span.error.type)   # failed calls between services
{resource.service.name="gateway" && span.error.type = "ConnectTimeout"} # couldn't even connect
```
From the terminal (anonymous, through Grafana's datasource proxy):
```bash
T=http://localhost:8008/api/datasources/proxy/uid/tempo
curl -s -G "$T/api/search" --data-urlencode 'q={status=error}' --data-urlencode "start=$(( $(date +%s) - 600 ))" --data-urlencode "end=$(date +%s)"
curl -s -H 'Accept: application/json' "$T/api/traces/<trace_id>"            # one whole trace (OTLP JSON)
curl -s "$T/api/v2/search/tag/resource.service.name/values"                 # which services send traces
```
Every log line has `trace_id`: copy it into the dashboard's **Trace ID** box. A trace's "Logs for this trace" button jumps back to Loki.

## LogQL (step 2.2): Grafana → Explore → Loki, or the ShopVerse dashboard's Logs row
```logql
{namespace="shop", app="cart"}                                   # all cart logs (a label selector is required)
{namespace="shop", level="ERROR"}                                # all errors (labels: namespace, pod, container, app, level)
{namespace="shop"} |= "8a1c17a2be6247b9"                         # one request's journey (search TEXT, never a label)
{app="gateway"} | json | status >= 500                           # parse JSON, filter a field
{app="gateway"} | json | duration_ms > 100 | line_format "{{.route}} {{.duration_ms}}ms"
{namespace="shop", level="ERROR"} | json | logger != "access"    # fields need | json (logger is NOT a label)
sum by (app) (count_over_time({namespace="shop", level="ERROR"}[5m]))                     # errors per app
sum by (app, msg) (count_over_time({namespace="shop", level="ERROR"} | json | logger != "access" [5m]))  # error types
```
From the terminal (anonymous, through Grafana's datasource proxy):
```bash
curl -s -G 'http://localhost:8008/api/datasources/proxy/uid/loki/loki/api/v1/query_range' \
  --data-urlencode 'query={app="cart", level="ERROR"}' --data-urlencode "start=$(( ($(date +%s)-300) * 1000000000 ))"
curl -s 'http://localhost:8008/api/datasources/proxy/uid/loki/loki/api/v1/label/app/values'
kubectl -n observability logs deploy/alloy --tail=50      # is the collector healthy?
```
Every response has an `X-Request-ID` header: paste it into the dashboard's Request ID box.

## Python / uv (step 0.1)
```bash
uv python install 3.12          # download a uv-managed Python 3.12 (system Python untouched)
uv python list                  # Python versions uv can see / has installed
uv run python --version         # run a command with the project's Python (.python-version = 3.12)
```
uv init --bare --name hello     # new project: just a pyproject.toml
uv add fastapi "uvicorn[standard]"   # add runtime dependencies (updates pyproject.toml + uv.lock + .venv)
uv add --dev pytest httpx       # add test-only dependencies (dev group, not shipped in images)
uv remove --dev httpx           # remove a dependency
uv sync                         # make .venv match uv.lock exactly
uv run pytest -q                # run tests with the project's environment
uv run uvicorn app.main:app --port 8000   # run the service locally (Ctrl+C to stop)

## Version checks (step 0.1)
```bash
kind version
helm version
k9s version --short
kubectl version --client
uv --version
```

## Remediator (step 8.1): from `pagerless/`, as ServiceAccount pagerless/pagerless-remediator
```bash
uv run python -m pagerless.remediate verify                          # 25 fence checks, all dry runs
uv run python -m pagerless.remediate scale catalog 3 --dry-run       # plan only (?dryRun=All)
uv run python -m pagerless.remediate scale catalog 3
uv run python -m pagerless.remediate restart cart
uv run python -m pagerless.remediate rollback catalog [--to-revision N] [--dry-run]
uv run python -m pagerless.remediate drain pagerless-worker [--dry-run]
uv run python -m pagerless.remediate uncordon pagerless-worker
tail -3 reports/actions.jsonl                                        # audit trail of real actions
kubectl auth can-i create pods --subresource=eviction -n shop --as=system:serviceaccount:pagerless:pagerless-remediator
kubectl get validatingadmissionpolicy pagerless-remediator-deployments -o jsonpath='{.status.typeChecking}'
kubectl diff -k k8s/shop                                             # what an apply would really change
kubectl -n shop get pdb                                              # disruption budgets
kubectl -n shop get rs -l app=catalog -o json                        # revisions + revision-history annotations
```

## Guardrails (step 8.2): from `pagerless/` (local compose Redis db 4)
```bash
uv run python -m pagerless.remediate request scale catalog --replicas 3 --mode auto --why "<alert>"
uv run python -m pagerless.remediate request rollback catalog --mode observe      # what WOULD it do?
uv run python -m pagerless.remediate pending
uv run python -m pagerless.remediate approve <id>      /   deny <id>
uv run python -m pagerless.remediate escalations
uv run python -m pagerless.remediate pause "incident review"   /   resume          # kill switch
docker compose exec -T redis redis-cli -n 4 ZRANGE pagerless:guard:actions 0 -1 WITHSCORES   # the budget
docker compose exec -T redis redis-cli -n 4 DEL pagerless:guard:actions                       # operator reset
kubectl -n shop get deploy catalog -o jsonpath='{.metadata.annotations.pagerless\.dev/rolled-back-from}'
tail -3 reports/guard.jsonl
```

## Verify & auto-revert (step 8.3): from `pagerless/`
```bash
uv run python -c "from pagerless.remediate.health import snapshot; print(snapshot(60))"   # gateway health now
uv run python -m pagerless.remediate request rollback catalog --mode auto            # verifies + undoes if worse
uv run python -m pagerless.remediate request scale catalog --replicas 3 --mode auto --no-verify
uv run python -m pagerless.remediate resolve          # after checking: clear an action whose process died
uv run python -m pagerless.agent --live --remediate auto "gateway 5xx error rate above 5% for the last minute"
docker compose exec -T redis redis-cli -n 4 GET pagerless:guard:inflight
docker context ls                                     # which engine runs Docker (here: OrbStack)
```

## Postmortems (step 8.4): from `pagerless/`
```bash
uv run python -m pagerless.postmortem list                                  # ended remediations, 📝 = written
uv run python -m pagerless.postmortem write <decision-id> [--report reports/<investigation>.json] [--no-llm] [--no-kb]
ls -t reports/postmortems/ | head                                           # the Markdown files
uv run python -c "from pagerless.postmortem.build import impact_window; print(impact_window('<paged ISO>', '<ended ISO>'))"
uv run python -m pagerless.kb search "<symptoms>"                           # postmortems come back as kind postmortem
```

## SRE-Bench (steps 9.1–9.2): from `chaos/runner/` (grader side; run from a clean worktree)
```bash
uv run python -m runner list                      # 16 scenarios: 12 faults, red herrings, negatives
uv run python -m runner validate                  # server-side dry run of every scenario (+ decoy targets)
caffeinate -i uv run python -u -m runner repro [scenario …] --runs 2    # reproducibility (no agent, no LLM)
uv run python -m runner rescore ../../bench/results/repro-<ts>.json     # re-apply the current fingerprint
uv run python -m runner bench new --per-scenario 3 --seed 7             # 36-run plan (12 paging scenarios × 3), fixed by the seed
caffeinate -i uv run python -u -m runner bench run <id> --max-runs 12 --remediate auto   # a day's batch
uv run python -m runner bench report <id>                               # docs/bench/<id>/README.md + charts (correlator per run, inside the 48 h of telemetry: run it after each batch)
orb start                                                               # start OrbStack (the Docker engine) after a Mac restart
git worktree prune                                                      # forget worktrees whose folder was deleted
pmset -g ps                                                             # AC power or battery? ("No adapter attached" = not charging)
pmset -g log | grep -E 'Entering Sleep|  Wake  '                        # did the Mac sleep (Clamshell Sleep = lid closed)?
curl -s localhost:8009/api/v1/query --data-urlencode 'query=count(up)' --data-urlencode time=<ISO>   # does Prometheus still have data at that time?
```

## Phase 10: Helm chart, CI, MCP, publishing (steps 10.1–10.4)
```bash
python3 charts/pagerless/build.py [--check]                       # regenerate the chart from k8s/ (--check = drift test)
helm dependency build charts/pagerless                            # fetch the 6 pinned platform charts (Chart.lock)
helm lint charts/pagerless -n observability                       # static checks
helm template pagerless charts/pagerless -n observability --show-only templates/shop.yaml | kubectl apply --dry-run=server -f -   # validate against the API server, change nothing
CLUSTER=<name> ./scripts/build-images.sh                          # build + load our images into a kind cluster
helm install pagerless charts/pagerless -n observability --create-namespace --wait --timeout 25m   # everything, one command
./scripts/ci.sh unit|chart|e2e                                    # exactly what CI runs
gh run watch <run-id> --repo Dr-Tee-01/pagerless --exit-status     # wait for a CI run
cd pagerless && uv run python -m pagerless.mcpserver              # MCP server over stdio (Claude Desktop starts it; docs/mcp.md)
uv run python -m runner bench new --per-scenario 3 --seed 11 <scenario …>   # a bench over a subset (ablation)
uv run python -m runner bench compare v1=<id> v2=<id> --scenarios <…> --name <dir>   # versions side by side
git bundle create .git/<name>.bundle --all                        # backup of every branch before rewriting history
git filter-branch --env-filter '…' --msg-filter '…' -- --branches  # rewrite authors / messages on every branch
git -c credential.helper='!gh auth git-credential' push origin main # push over HTTPS with the gh login
gh workflow run ci.yml --repo Dr-Tee-01/pagerless --ref main      # run CI by hand (includes the e2e mini-benchmark)
gh run view <id> --log --job <job-id> | sed -n '/DIAGNOSTICS/,$p'  # read ci.sh's failure diagnostics
sudo sysctl -w fs.inotify.max_user_watches=524288 fs.inotify.max_user_instances=512   # kind on Linux ("too many open files")
```
