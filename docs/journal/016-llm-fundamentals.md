# 016 — LLM fundamentals: a swappable client, Gemini behind it

**Date:** 2026-11-17 · **Roadmap step:** 4.1 · **Branch:** `step/4.1-llm-fundamentals` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 3: break things on purpose            ✅ (faults + answer key)
Phase 4: Agent v0, diagnose only            → 🎯 M3 MVP
   ✅ 4.1 LLM fundamentals: talk to a model   ← this entry
      4.2 agent tools (Kubernetes, Prometheus, Loki, deploy history)
      4.3 investigation loop
      4.4 first eval against the answer key
```
**Analogy:** we've built the hospital (ShopVerse), the monitors (observability) and the drills with sealed answers (chaos + answer key). Now we hire the doctor's brain: a consultant on the phone who can't see the patient but can ask us to run tests and read the results back.

## 🎯 Goal
An `LLMClient` the agent can use without knowing which provider is behind it, with text, tool calling and structured output, working on a real model (Gemini, free tier) and a mock. Done when: the same prompt works with both providers.

## 🧠 Concepts learned
- **Tokens, statelessness, tool calling, structured output, quotas/overloads/retries, provider abstraction** → [concepts/18-llm-fundamentals.md](../concepts/18-llm-fundamentals.md)
- **Free tiers are tiny and shared:** 20 requests/day per model, already used up on the first call of the day
- **Every call re-sends the whole conversation:** input tokens 173 → 337 → 408 over a three-step tool loop

## 🛠 What we built
| File | What it does |
|---|---|
| `pagerless/` (uv project, Python 3.12, `httpx2`, dev `pytest`) | The AI SRE itself; this step adds `src/pagerless/llm/` |
| `llm/types.py` | Provider-neutral `Message`, `ToolSpec`, `ToolCall`, `Response`, `Usage`, errors `LLMError` / `RateLimited` / `Unavailable` |
| `llm/base.py` | The `LLMClient` protocol: `complete(messages, system, tools, response_schema, max_output_tokens)` |
| `llm/gemini.py` | Gemini REST (`v1beta generateContent`): translation both ways, key in a header, thought signatures round-tripped, 429/503/timeout handling |
| `llm/fallback.py` | Try models in order on quota/overload only |
| `llm/mock.py` | Scripted fake LLM that records requests |
| `llm/__init__.py` | `from_env()` + `.env` loader (environment wins; inline comments allowed) |
| `llm/__main__.py` | Demos: `ask`, `tools` (canned data), `json` |
| `tests/test_llm.py` | 16 offline tests (fake network) + 1 opt-in live test |
| `scripts/check-secrets.sh` | Also checks every `*_KEY/_TOKEN/_SECRET` in `.env`, refuses a staged `.env`, flags `AIza…` keys |
| `.env` (git-ignored, mode 600) / `.env.example` (committed) | The key / the template |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | WebSearch (ai.google.dev) | Does Gemini have a free tier? | Yes for Flash models; limits change without notice |
| 2 | `git check-ignore -v .env`; `grep -c GEMINI .env` | Is `.env` safe and empty? | Ignored by `.gitignore:3 *.env`; no `.env` yet |
| 3 | `umask 077; printf … > .env`; `git status --ignored .env` | Store the key | `-rw-------`, `!! .env` (ignored) |
| 4 | Edit `scripts/check-secrets.sh` | Guard API keys too | |
| 5 | Stage a file containing the key → check; `git add -f .env` → check; clean → check | 💥 Break it on purpose | exit **1** ("GEMINI_API_KEY from .env is in the staged changes"), exit **1** (+ "a .env file is staged"), exit **0** (4 checked); nothing left staged |
| 6 | `gemini_models.py` (`GET /v1beta/models`) | Does the key work? | **49 models**, incl. `gemini-3.8-flash`, `gemini-3.1-flash-lite` |
| 7 | `gemini_hello.py` → `gemini-3.8-flash` | First prompt | 💥 **429 RESOURCE_EXHAUSTED**: `generate_content_free_tier_requests, limit: 20, model: gemini-3.8-flash`, retry in **16 h 46 m** |
| 8 | Same, `gemini-3.5-flash` and `gemini-3.1-flash-lite` | Other models' own quotas | 3.5: **503 "high demand"**; flash-lite: ✅ correct answer, **17 in + 32 out = 49 tokens**, 19.6 s |
| 9 | `git switch -c step/4.1-llm-fundamentals`; `uv init --package --name pagerless --python 3.12` in `pagerless/` | Project | Created; removed the `authors` block uv copied from git config |
| 10 | `uv add httpx2` | 💥 | `Expected a Python module at: src/pagerless/__init__.py` (uv's template file had been removed) |
| 11 | Write the package, then `uv add httpx2`, `uv add --dev pytest` | 🔧 | httpx2 2.16.2, pytest 9.2.0 |
| 12 | `from_env().name` | Build from `.env` | `fallback(gemini:gemini-3.1-flash-lite, gemini:gemini-3.8-flash, gemini:gemini-3.5-flash)` |
| 13 | `python -m pagerless.llm ask` | Plain prompt | flash-lite, **3.73 s**, in=36 (system instruction included) out=27 |
| 14 | `python -m pagerless.llm tools` | Tool calling | model called `get_pods({"service":"catalog"})`, then `get_logs` **for the crashing pod**, then answered: 0.9.3 pods crash-loop on a missing `CATALOG_PRICING_SERVICE_URL`. Input tokens **173 → 337 → 408** |
| 15 | `python -m pagerless.llm json` | Structured output | `{"fault_type": "bad_deploy", "root_cause_service": "catalog", "confidence": 0.95, …}` in **46.19 s** |
| 16 | `uv run pytest -q` | Offline tests | **16 passed, 1 skipped** |
| 17 | `PAGERLESS_LIVE_LLM=1 uv run pytest -q -k live` | Same prompt, real + mock | **1 passed** ✅ done-when |
| 18 | `.env.example`; fix inline comments in `load_dotenv`; tests | Template; 🔧 parser | 16 passed |

About 8 free-tier requests were used on `gemini-3.1-flash-lite`.

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| First call: 429, daily quota of 20 already used | Free quota is per Google project and model and can be spent elsewhere; the agent must handle "no quota" gracefully |
| Other models had their own quota; one was overloaded (503) | A fallback chain of free models makes the free tier usable for development |
| Latency 1.7–46 s | Free-tier performance isn't stable: generous timeouts; benchmark timings must name the model/tier |
| Input tokens grew each tool step | Statelessness: the agent will need small tool results and a step cap |
| The model chose the right pod to inspect | Tool calling is enough for a simple investigation; 4.3 makes it systematic |
| Structured output used the exact answer-key vocabulary | 4.4 can grade by comparing fields |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| `429 RESOURCE_EXHAUSTED … limit: 20, model: gemini-3.8-flash` | Free-tier daily quota already used | Default chain starts with `gemini-3.1-flash-lite`; `FallbackClient`; never wait out long delays |
| `503 UNAVAILABLE … high demand` | Popular model overloaded | Backoff retries, then next model |
| `uv add`: `Expected a Python module at: src/pagerless/__init__.py` | Build backend needs the package to exist | Write the package first |
| f-string `SyntaxError` in a scratch script (backslash in expression) | Python < 3.12 rule (system python3 is 3.9) | Build the string outside the f-string |
| `.env.example` style `KEY=value   # comment` would be read as the value | Simple parser | Strip ` #…`; test |

## 🤔 Decisions made
- Gemini free tier first, plain REST, mock as the second provider, model fallback chain → [ADR-0018](../decisions/0018-gemini-first-provider.md) (amends ADR-0003)

## ✅ Check your understanding
1. Why did the second tool-loop call send ~2× the tokens of the first?
2. A model answers `get_pods({"service": "catalog"})`. Who runs it, and how does the result get back?
3. Why does the client wait out a 7 s rate limit but not a 16 h one, and why is a 400 never retried?

<details><summary>Answers</summary>

1. The model has no memory: the second call contains the first question, the model's tool call and the tool's result, plus the system instruction and tool specs.
2. Our code runs it (the model only produced JSON naming a function and arguments). We append a `tool` message with the result and call the model again.
3. A short delay is cheaper than failing; a 16 h delay means the daily quota is gone, so raise it (and let the fallback try another model). A 400 means the request itself is wrong (or the key), so it fails the same way every time.
</details>

## 💼 Interview talking points
- "I wrote a provider-neutral LLM interface and a Gemini backend over plain REST, so I understand the wire format: role mapping, function declarations, function responses, and Gemini 3's thought signatures that must be round-tripped."
- "On day one the free tier returned 429 with a 16-hour retry delay. I designed the retry policy around the error type: wait out short limits, fall back to another model on quota or overload, never retry a 400."
- "Agents are expensive because models are stateless: our 3-step loop re-sent 173, then 337, then 408 input tokens. That's why tool results need to be summarised and loops capped."
- "Diagnoses are structured output in the benchmark's fixed vocabulary, so grading is a field comparison."

## ❓ Open questions / revisit later
- **Quota for 4.4 / SRE-Bench:** 20 requests/day per model won't cover a 10-run eval. Options: paid Gemini tier (prepay ≥ $5), Ollama, Anthropic. **User decision (money).**
- Ollama provider (roadmap's original second provider) when RAM allows.
- Count tokens before sending (`countTokens`) to enforce a per-investigation budget.
- Metrics for LLM calls (tokens, latency, errors by model) on the Grafana dashboard.
- **Rotate the API key** in Google AI Studio (it was pasted in the chat).

## ⏭ Next step
**4.2 Agent tools:** real `get_pods`, `get_deploy_history`, `query_metrics` (PromQL) and `search_logs` (LogQL), using a **read-only Kubernetes ServiceAccount** that can't see `chaos-mesh.org`, `sre_bench`, or `pods/exec`.
