# 0003 — Put the LLM behind a swappable interface

**Date:** 2026-11-16 · **Status:** Accepted · amended by [ADR-0018](0018-gemini-first-provider.md) (Gemini first, mock as second provider)

## Context
The AI SRE agent needs an LLM that is good at **multi-step tool calling**. API models (e.g. Claude) are strongest but cost money per use. Local models (via Ollama) are free but weaker, and use 4–8 GB RAM that the cluster also needs.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| API model only | Best agent quality | Costs money; needs internet |
| Local model only | Free, offline | Weaker tool calling; competes for RAM |
| **One interface, both backends** | Use cheap/local while developing, strong model for benchmarks and the demo; compare them in SRE-Bench | Slightly more code up front |

## Decision
Write a small `LLMClient` interface (send messages + tool definitions → get text/tool calls back) with an implementation per provider, chosen by config (`LLM_PROVIDER=anthropic|ollama`).

## Consequences
- ✅ Development can cost ~$0; final benchmark runs use the strong model.
- ✅ SRE-Bench can report **accuracy vs cost per model** — a great README chart.
- ✅ A good design talking point in interviews (dependency inversion, vendor lock-in).
- ⚠️ Tool-calling formats differ between providers — the interface must normalise them.
- 💸 Set a monthly spending cap in the API provider's console before running benchmarks.
