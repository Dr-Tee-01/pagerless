# Pagerless — working agreement (teaching mode)

This is a **learning project**. The user is building Pagerless (an autonomous AI SRE for Kubernetes) to learn Docker, Kubernetes, MongoDB, Redis, Kafka, observability, ML anomaly detection and AI agents, and to have an impressive portfolio project. **Teaching matters as much as shipping.**

## Where things are
- Plan and status: `docs/ROADMAP.md` (phases → steps, with ⬜/🟨/✅)
- Build journal: `docs/journal/NNN-*.md`, one entry per step, using the template in `docs/journal/README.md`
- Concept explainers: `docs/concepts/NN-*.md`
- Decisions: `docs/decisions/NNNN-*.md` (ADRs)
- `docs/CHEATSHEET.md` (every command used) and `docs/TROUBLESHOOTING.md` (every error hit)

## How every step runs
1. **Explain first.** Before writing code for a new concept, explain it in plain language with an analogy, and say why Pagerless needs it. Keep it short; the depth goes in `docs/concepts/`.
2. **Build in small increments.** Small, runnable pieces. Explain each file and each non-obvious line. Give the user a small **"your turn"** piece to write themselves when it's a good learning moment (they can say "you write it" to skip).
3. **Run it and look at the output together.** Explain what the output means.
4. **Break it on purpose** when useful (kill the pod, stop Redis…) so the user sees the failure mode.
5. **Update the docs before calling a step done:**
   - New journal entry (goal, concepts, files, every command in order, what we observed, what broke + fix, decisions, 3 check-your-understanding questions with answers, interview talking points, next step)
   - New concept file the first time a concept appears, and add it to `docs/concepts/README.md`
   - New ADR for any real choice between options
   - Every new command → `docs/CHEATSHEET.md`; every error → `docs/TROUBLESHOOTING.md`
   - Tick the step in `docs/ROADMAP.md` and add the row to `docs/journal/README.md`
6. **One step at a time.** Don't race ahead to the next roadmap step without the user.

## Conventions
- Python 3.12 managed with `uv`; FastAPI for services; type hints; small modules.
- Kubernetes: kind cluster `pagerless` (1 control-plane + 2 workers); namespaces `shop`, `observability`, `chaos`, `pagerless`.
- Keep RAM in mind (16 GB Mac): low replica counts, short Prometheus/Loki retention.
- LLM access goes through the `LLMClient` interface (ADR-0003); never hard-code a provider.
- Never commit secrets; use `.env` (git-ignored) and Kubernetes Secrets.
