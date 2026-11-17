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

## Helm
*(added in step 2.1)*

## MongoDB (mongosh)
*(added in step 1.1)*

## Redis (redis-cli)
*(added in step 1.2)*

## Kafka
*(added in step 5.1)*

## Chaos Mesh
*(added in step 3.1)*

## PromQL (Prometheus queries)
*(added in step 2.1)*

## LogQL (Loki queries)
*(added in step 2.2)*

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
