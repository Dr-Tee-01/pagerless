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
```

## Docker (step 0.1+)
```bash
docker info                     # is the engine running? CPUs, memory limit, OS (shows "OrbStack")
docker info --format '{{.MemTotal}}'   # just the memory available to containers (bytes)
```
*(more added in step 0.2)*

## kind
*(added in step 0.3)*

## kubectl
*(added in step 0.3)*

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
*(project and package commands, `uv init` / `uv add`, come in step 0.2)*

## Version checks (step 0.1)
```bash
kind version
helm version
k9s version --short
kubectl version --client
uv --version
```
