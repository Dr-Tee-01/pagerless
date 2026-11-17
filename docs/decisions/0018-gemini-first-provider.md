# 0018 — Gemini (free tier) as the first LLM provider, over REST, with a model fallback chain

**Date:** 2026-11-17 · **Status:** Accepted · **Amends:** [ADR-0003](0003-swappable-llm-provider.md) (which named `anthropic|ollama`)

## Context
Phase 4 needs a real model with tool calling and structured output. The user preferred not to pay yet, and asked for Google's Gemini API. Local models (Ollama) need ~5 GB RAM next to the kind cluster on a 16 GB Mac.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| First provider | **Gemini, free tier** | Anthropic (paid); Ollama (local) | $0, strong tool calling and JSON Schema output; the interface keeps the others one class away |
| Second "provider" for the roadmap's "same prompt works with both" | **MockClient** (scripted) | Ollama | Free, offline, deterministic tests; Ollama's RAM cost postponed |
| Client | **Plain REST via httpx2** | Google's `google-genai` SDK | Teaches the wire format; one dependency, same library as the services; full control over retries |
| Quota strategy | **`FallbackClient` over `GEMINI_MODELS` (default `gemini-3.1-flash-lite, gemini-3.8-flash, gemini-3.5-flash`)** | One model | Free quota is per model (20 requests/day on `gemini-3.8-flash`, already used up on day 1); 503 "high demand" happens |
| Retries | **429: wait only if Google's `retryDelay` ≤ 30 s; 5xx/timeouts: 2 s, 4 s; 4xx: never** | Retry everything | A daily quota says "retry in 16 h"; a bad request fails the same way every time |

## Decision
`pagerless/src/pagerless/llm/`: `types.py` (Message, ToolSpec, ToolCall, Response, Usage, errors), `base.py` (`LLMClient` protocol), `gemini.py`, `mock.py`, `fallback.py`, `from_env()` reading the repo-root `.env` (`LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODELS`). The key travels only in the `x-goog-api-key` header.

## Consequences
- ✅ Phase 4 costs $0 to develop; all tests run offline.
- ✅ Tool calling and structured output verified live (diagnosis `bad_deploy`/`catalog` on canned evidence).
- ⚠️ **Free-tier limits are small and change without notice**: enough for building, likely not for 4.4's 10-run eval (10–30 calls per investigation) or SRE-Bench. Revisit then: paid tier (prepay ≥ $5), Ollama, or another provider. **This is the user's decision (money).**
- ⚠️ Free-tier latency varied 1.7–46 s: generous timeouts; MTTD numbers must note the model/tier.
- ⚠️ Google's terms let free-tier prompts be used to improve their products: send only ShopVerse telemetry, nothing personal.
- ⚠️ The API key was shared in the chat transcript: rotate it in Google AI Studio when convenient.
