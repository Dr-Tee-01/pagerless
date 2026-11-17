# 001 — Toolchain setup

**Date:** 2026-11-16 · **Roadmap step:** 0.1 · **Time spent:** ~25 min (most of it Homebrew downloading)

## 🎯 Goal
Install every tool Phase 0 needs, set up the project folder layout and a git repo, and make sure nothing touches the system Python.

## 🧠 Concepts learned
- **Containers vs virtual machines:** namespaces, cgroups and layered filesystems; why Docker on a Mac needs a Linux VM (OrbStack) → [concepts/02-toolchain-and-containers.md](../concepts/02-toolchain-and-containers.md)
- **What each tool is for:** brew, OrbStack, docker, kind, kubectl, k9s, helm, uv, git (same file)
- **Why not system Python:** uv-managed Python versions and per-project virtual environments (same file)

## 🛠 What we built
| File / folder | What it does |
|---|---|
| `services/` | ShopVerse microservices (one folder per service) |
| `pagerless/` | The AI SRE: llm, agent, tools, detectors, correlator, remediator, postmortem |
| `k8s/` | Kubernetes config: kind cluster, manifests per namespace, Helm charts later |
| `chaos/` | Chaos Mesh experiments + scenario runner (ground truth) |
| `bench/` | SRE-Bench |
| `observability/` | Prometheus / Grafana / Loki / Tempo / OTel configs and dashboards |
| `dashboard/` | React UI |
| `scripts/` | Helper scripts |
| each `*/README.md` | Explains what goes in that folder and in which phase |
| `.python-version` | Contains `3.12`: tells uv which Python this project uses |
| `.gitignore` | Keeps secrets (`.env`, keys, kubeconfigs), caches, large ML artefacts and benchmark output out of git |
| `.git/` | New git repository on branch `main` (**nothing committed yet**; that's your turn below) |

## ⌨️ Commands run (in order)
```bash
brew install kind helm k9s uv          # installs all four tools (~10+ min on a slow network)
docker info --format '...'             # engine is up: Docker 29.8.2 on OrbStack, 10 CPUs, ~8 GB RAM
mkdir -p services pagerless k8s chaos bench observability dashboard scripts
echo "3.12" > .python-version          # pin the project's Python version
git init -b main                       # create the repo; first branch named "main"
uv python install 3.12                 # downloads Python 3.12.16 (24 MB, ~3 s)
uv run --no-project python --version   # → Python 3.12.16
/usr/bin/python3 --version             # → Python 3.9.6 (system Python untouched ✅)
kind version; helm version --short; k9s version --short; kubectl version --client; uv --version
echo 'SECRET=x' > .env && git check-ignore -v .env; rm .env   # proves .env would never be committed
which -a kubectl                       # where does kubectl come from? → OrbStack's bundled copy
```

## 👀 What we observed
| Tool | Version | Notes |
|---|---|---|
| kind | 0.33.0 | |
| helm | **4.3.2** | Helm 4: most online tutorials still show Helm 3; basic commands are the same |
| k9s | 0.51.0 | |
| kubectl | 1.33.9 | **Bundled with OrbStack** (`/usr/local/bin/kubectl` → OrbStack.app) |
| uv | 0.13.8 | |
| Python (project) | 3.12.16 | Chosen automatically from `.python-version` |
| Python (system) | 3.9.6 | Unchanged, as intended |
| Docker engine | 29.8.2 on OrbStack | **Memory limit ≈ 8 GB** (8,392,671,232 bytes) |

`git check-ignore -v .env` printed `.gitignore:3:*.env  .env`, meaning rule 3 of `.gitignore` blocks it. Secrets are safe from accidental commits.

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `brew install` ran past 10 minutes | Slow downloads (the bottles were 10–140 MB each) | Nothing to fix: ran it in the background and continued with other work |
| uv warning: `~/.local/bin is not on your PATH` | uv can put Python launchers there, but your shell doesn't search that folder | **Ignored on purpose:** we always use `uv run …`, which finds the right Python itself. Run `uv python update-shell` if you ever want `python3.12` directly in your terminal |

## 🤔 Decisions made
- Kept **OrbStack's bundled kubectl** for now; decide in step 0.3 whether to install a newer one (see open questions).
- No new ADRs: everything followed ADR-0001/0002.

## ✅ Check your understanding
1. Why does OrbStack need a Linux VM at all, and why does its memory limit matter for this project?
2. What are the two jobs of `.python-version` and `uv run`?
3. Why does `.gitignore` list `.env` but allow `.env.example`?

<details><summary>Answers</summary>

1. Containers share the host's **Linux** kernel and macOS isn't Linux, so OrbStack runs a small Linux VM and every container runs inside it. Every container we run (all 3 kind nodes, MongoDB, Kafka, Prometheus…) shares that one **~8 GB** budget, so we must plan memory or pods will be killed or stuck `Pending`.
2. `.python-version` declares which Python the project uses (3.12). `uv run` runs a command with that Python and the project's virtual environment, without touching system Python or needing PATH changes.
3. `.env` holds **real secrets** (API keys) and must never be committed. `.env.example` is a template with placeholder values showing which variables exist, which is safe and useful to commit so others know what to set.
</details>

## 💼 Interview talking points
- "I isolate project toolchains: uv-managed Python per project, never system Python, versions pinned in the repo."
- "I set up `.gitignore` to block secrets and kubeconfigs from day one, and verified it with `git check-ignore`."
- "I budgeted memory up front, because on a Mac every container shares the runtime VM's memory, and the full observability + Kafka stack is heavy."

## ❓ Open questions / revisit later
- ✅ **Resolved in step 0.3:** the cluster runs 1.37, so we installed kubectl 1.37.2 with Homebrew (ADR-0005). Original note: **kubectl version skew:** kubectl is supported within ±1 minor version of the cluster. Once the kind cluster exists (step 0.3), compare `kubectl version` client vs server; if they're more than 1 minor apart, run `brew install kubectl`.
- **OrbStack memory:** ~8 GB is just under our ~8.5 GB full-stack budget. Before Phase 2, raise it to ~10 GB in OrbStack → Settings → System → Memory limit.
- Work-laptop licensing for OrbStack (from 000) is still open.

## ⏭ Next step
**0.2 Docker fundamentals:** write a tiny FastAPI "hello" service, containerise it with a multi-stage Dockerfile, and learn images, layers, ports and the build cache by breaking things.
