# 000 — Project kickoff

**Date:** 2026-11-16 · **Roadmap step:** — (before Phase 0) · **Time spent:** one planning session

## 🎯 Goal
Choose a project that impresses recruiters **and** is exciting to build, that teaches MongoDB, Kafka, Docker, Kubernetes, Redis and AI together; then plan it and set up a way to learn while building.

## 🧭 How we got here
1. Looked at which AI startups hire developers and what they ask in interviews: DSA, system design with an AI angle, LLM concepts (RAG, agents, evals), ML basics, backend fundamentals.
2. Explored many project domains (compliance RAG, climate monitor, science and tech ideas…). None were exciting enough.
3. **Picked: a self-healing infrastructure / AI SRE.** Reasons:
   - It's the most directly "hireable" project for backend, infra and AI-engineering roles.
   - It uses Kubernetes deeply, and Kafka, Redis and MongoDB each do a real job.
   - It covers agents, tool calling, RAG and evals, plus ML anomaly detection.
   - Commercial products exist (Datadog Bits AI, PagerDuty AIOps, Resolve.ai, Cleric; open source K8sGPT and HolmesGPT), which proves the problem is real. **We stand out with the full loop (detect → diagnose → fix → verify → postmortem), safety guardrails, and a benchmark with real numbers.**

## 🧠 Concepts learned
- **SRE basics:** incidents vs alerts, SLI/SLO/error budget, MTTD/MTTR, root cause vs symptom, blameless postmortems → [concepts/01-sre-basics.md](../concepts/01-sre-basics.md)

## 🖥 Machine check
| Item | Result | Notes |
|---|---|---|
| RAM | **16 GB** | Enough for the full stack if we're careful (~8.5 GB budget) |
| CPU | 10 cores, Apple Silicon (arm64) | Container images must support `arm64` (most do) |
| Disk free | 373 GB | Plenty |
| macOS | 26.6 | |
| Homebrew | ✅ 7.0.13 | Used to install everything else |
| git | ✅ 2.50.1 | |
| Docker | ✅ 29.8.2 via **OrbStack** | Container runtime (ADR-0002) |
| kubectl | ✅ installed | |
| Node.js | ✅ v26 | For the dashboard later |
| Python | ⚠️ 3.9.6 (system) | Too old; we'll install 3.12 with `uv` |
| kind, helm, k9s, uv | ❌ missing | Installed in step 0.1 |
| Go | ❌ missing | Optional (only if we write a service in Go) |
| Ollama | ❌ missing | Optional (local LLM, ADR-0003) |

## ⌨️ Commands run
```bash
sysctl -n hw.memsize            # RAM in bytes → 16 GB
sysctl -n hw.ncpu               # CPU cores → 10
uname -m                        # CPU architecture → arm64 (Apple Silicon)
df -h /                         # free disk space
command -v kind                 # check whether a tool is installed (repeated per tool)
```

## 🤔 Decisions made
- Kubernetes runs locally on **kind**, 3 nodes → [ADR-0001](../decisions/0001-local-kind-cluster.md)
- Container runtime: **OrbStack** (already installed), with Colima as fallback if licensing is an issue → [ADR-0002](../decisions/0002-container-runtime.md)
- LLM behind a **swappable interface** (local or API) → [ADR-0003](../decisions/0003-swappable-llm-provider.md)
- **MVP before Kafka:** working demo by about week 6 → [ADR-0004](../decisions/0004-mvp-before-kafka.md)
- Cost: everything free except LLM API usage (about $0–30 total). Set a spending cap.

## 🛠 What we built
| File | What it does |
|---|---|
| `README.md` | Project overview (the portfolio front page) |
| `CLAUDE.md` | Working agreement: how we build and teach, conventions |
| `docs/ROADMAP.md` | 11 phases, about 40 steps, 7 milestones, machine budget |
| `docs/journal/` | This journal + entry template |
| `docs/concepts/` | Concept index + first explainer (SRE basics) |
| `docs/decisions/` | 4 ADRs + template |
| `docs/CHEATSHEET.md`, `docs/TROUBLESHOOTING.md` | Command and error logs |

## ✅ Check your understanding
1. What is Pagerless, in one sentence?
2. Why do we break our own system on purpose?
3. Which two numbers will be the headline of SRE-Bench, and what do they measure?

<details><summary>Answers</summary>

1. An AI agent that detects, diagnoses and safely fixes failures in a Kubernetes system on its own, then writes the postmortem.
2. To create realistic failures **with known ground truth** (we know exactly what we broke), so we can measure whether the agent found the right cause and how fast. Without ground truth there's no benchmark.
3. **MTTD** (time from fault to detection) and **MTTR** (time from fault to recovery). Root-cause accuracy is the third key number.
</details>

## 💼 Interview talking points
- "I chose this because incident response is a real, expensive problem, and AI-SRE products are an active category. My version differs by closing the full loop with safety guardrails and proving it with a benchmark."
- "I deliberately built a diagnose-only MVP before adding Kafka, so I had a working demo early and could introduce Kafka once I felt the problem it solves."

## ❓ Open questions / revisit later
- Is this a work laptop? If so, confirm OrbStack licensing or switch to Colima (ADR-0002).
- Which LLM provider and model for the agent? (Decide in step 4.1.)
- Write one service in Go? (Decide in Phase 1; optional.)

## ⏭ Next step
**0.1 Toolchain:** install kind, helm, k9s and uv (+ Python 3.12), create the folder layout and git repo, first commit.
