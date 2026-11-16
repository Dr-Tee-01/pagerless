# 02 — The toolchain, and containers vs virtual machines

## In one sentence
A **container** packages an app with everything it needs (libraries, runtime, config) so it runs the same everywhere. Our toolchain is the set of tools that build, run and manage those containers: Docker for one container, Kubernetes for many, and helpers around them.

## Analogy: shipping containers
Before shipping containers, every cargo (barrels, sacks, crates) was loaded differently, slowly and with breakage. The steel shipping container standardised it: **any ship, train or truck can carry any container without caring what's inside.**

- **Docker image** = a sealed, labelled container with your app packed inside.
- **Docker container** = that container actually *in use* (a running process).
- **Kubernetes** = the port authority: decides which ship (node) each container goes on, replaces lost ones, and routes traffic to them.
- **Helm** = a catalogue of pre-packed container *sets* ("a Prometheus monitoring kit"), installed in one go.

## Containers vs virtual machines

```
   VIRTUAL MACHINES                       CONTAINERS
┌──────┐ ┌──────┐ ┌──────┐          ┌──────┐ ┌──────┐ ┌──────┐
│ App  │ │ App  │ │ App  │          │ App  │ │ App  │ │ App  │
│ Libs │ │ Libs │ │ Libs │          │ Libs │ │ Libs │ │ Libs │
│Guest │ │Guest │ │Guest │          └──┬───┘ └──┬───┘ └──┬───┘
│  OS  │ │  OS  │ │  OS  │             └────────┼────────┘
└──┬───┘ └──┬───┘ └──┬───┘           Container runtime
   └────────┼────────┘               ONE shared Linux kernel
       Hypervisor                         Host OS
        Host OS                          Hardware
       Hardware
```

| | Virtual machine | Container |
|---|---|---|
| What's isolated | A whole computer, with its own OS kernel | Just a process (its files, network and resource limits) |
| Size | GBs | MBs |
| Start time | Tens of seconds to minutes | Under a second |
| Overhead | Heavy (a full OS each) | Light (shares the host kernel) |
| Isolation strength | Stronger | Weaker (same kernel) |

**How containers work under the hood** (Linux kernel features):
- **Namespaces:** give a process its own view of process IDs, network, filesystem and hostname, so it thinks it's alone on the machine.
- **cgroups (control groups):** limit how much CPU and memory it may use. **This is how "out of memory" kills happen in Kubernetes** (the `OOMKilled` status we'll see in Phase 3).
- **Layered filesystem:** images are stacks of read-only layers, and a container adds a thin writable layer on top.

### Why Docker on a Mac needs a VM anyway
Containers share the **Linux** kernel, and macOS isn't Linux. So OrbStack runs **one small, fast Linux VM** and all containers run inside it. That's why OrbStack has a memory limit (currently 8 GB on your Mac): **every container we run shares that budget.**

Your Mac is **arm64** (Apple Silicon). Container images are built per CPU architecture, so we need images that support `arm64`. Most popular images do, and we'll build ours for arm64.

## Our toolchain: what each tool does

| Tool | What it is | Analogy | First real use |
|---|---|---|---|
| **Homebrew** (`brew`) | Package manager for macOS | App Store for developer tools | Installing everything below |
| **OrbStack** | Container runtime (Linux VM + Docker engine) | The engine room | Running any container |
| **Docker CLI** (`docker`) | Builds images and runs containers | The forklift | Step 0.2 |
| **kind** | Runs a Kubernetes cluster where each "node" is a Docker container | A model port on your desk | Step 0.3 |
| **kubectl** | Command-line client for any Kubernetes cluster | The port authority's radio | Step 0.3 |
| **k9s** | Live terminal dashboard for Kubernetes | CCTV of the port | Step 0.3 onward |
| **Helm** | Package manager for Kubernetes apps ("charts") | Catalogue of ready-made container sets | Step 2.1 (Prometheus) |
| **uv** | Fast Python version and package manager | One tool replacing pyenv + pip + venv | Step 0.2 |
| **git** | Version control | Save points with history | Every step |

### Note: Helm 4
Homebrew installed **Helm 4**, the newest major version. Most tutorials and Stack Overflow answers still show Helm 3. Day-to-day commands (`helm install`, `helm upgrade`, `helm repo add`) work the same. If a tutorial command fails, check the Helm 4 changelog first.

### Why uv instead of the system Python?
macOS ships Python 3.9 for its own use. **Never modify system Python.** `uv` installs separate Python versions it manages itself, and creates an isolated **virtual environment** (`.venv/`) per project, so each project has its own packages and versions don't clash. The `.python-version` file in the repo root tells uv "this project uses 3.12".

## How Pagerless uses it
- Every ShopVerse service and every Pagerless component is a **container image**.
- kind gives us a **3-node cluster** (1 control plane + 2 workers) inside OrbStack's VM, so we can test node-level failures like draining a node.
- Helm installs the heavy third-party stacks (Prometheus, Grafana, Loki, Kafka via Strimzi, Chaos Mesh).
- cgroup memory limits are exactly what our memory-leak scenario will hit.

## Common mistakes
- **Installing packages into system Python** (`sudo pip install …`). Use uv-managed environments.
- **Forgetting the runtime's memory limit.** If pods mysteriously die or stay `Pending`, check OrbStack's memory first.
- **Pulling amd64-only images on Apple Silicon.** They may fail or run slowly under emulation. Look for `linux/arm64` in an image's supported platforms.
- **Thinking containers are tiny VMs.** They're isolated *processes* sharing one kernel, which explains both their speed and their weaker isolation.

## Interview questions
1. What's the difference between a container and a virtual machine?
2. What Linux kernel features make containers possible?
3. What's the difference between a Docker image and a container?
4. Why does Docker on macOS need a virtual machine?
5. What does Helm add on top of plain Kubernetes manifests?

<details><summary>Answers</summary>

1. A VM virtualises hardware and runs a full guest OS with its own kernel. A container is an isolated process sharing the host's kernel. Containers are smaller and start in milliseconds; VMs give stronger isolation.
2. **Namespaces** (isolated view of processes, network, mounts, hostname), **cgroups** (CPU and memory limits), and **union/overlay filesystems** (layered images).
3. An **image** is a read-only template (layers plus metadata). A **container** is a running instance of an image with a writable layer on top. One image can run as many containers.
4. Linux containers need a Linux kernel and macOS has a different kernel (XNU), so a lightweight Linux VM runs underneath (OrbStack, Docker Desktop, Colima).
5. **Packaging and templating:** one chart bundles many manifests, `values.yaml` customises them per environment, and Helm tracks **releases**, so you can upgrade or roll back an entire app in one command.
</details>
