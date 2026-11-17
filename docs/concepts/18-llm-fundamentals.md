# 18 — LLM fundamentals: tokens, tool calling, structured output, provider abstraction

## In one sentence
A large language model (LLM) is a function from **text in → text out**, metered in **tokens**, with no memory between calls; **tool calling** lets it ask *us* to run functions and read the results, **structured output** forces its answer into a fixed JSON shape, and a **provider abstraction** keeps our code independent of which company's model sits behind it.

## Analogy: a brilliant consultant on the phone, with no memory
| LLM idea | Consultant |
|---|---|
| Stateless call | Every call they've forgotten the last one: you re-read the whole case file each time |
| Tokens | You pay per word read aloud and per word they say back |
| System instruction | "You are our SRE; be brief": said at the start of every call |
| Tool calling | They can't touch your servers, but can say "please run `get_pods catalog` and read me the result" |
| Structured output | "Answer on this form: fault type ☐, service ☐, confidence ___" |
| Rate limit (429) | Their secretary: "20 calls a day on the free plan; call back tomorrow" |
| 503 overload | "All lines are busy, try again shortly" |
| Provider abstraction | A switchboard: you dial "consultant", it routes to whichever firm you've configured |

## How it works

### Tokens
Models read and write **tokens**: chunks of roughly ¾ of a word (`CrashLoopBackOff` ≈ 4–5 tokens). Every response reports usage: our first call was `promptTokenCount 17, candidatesTokenCount 32`. Limits and prices are counted in tokens (and requests). Some models also spend **thinking tokens** reasoning before they answer.

### No memory: the whole conversation is re-sent
In our tool-calling demo, input tokens went **173 → 337 → 408** over three calls: each call carries the system instruction, the question, every earlier tool call and every tool result. Consequences for the agent: keep tool results **small and summarised**, cap the number of steps, and expect cost to grow with investigation length.

### Tool calling (a.k.a. function calling)
1. We send the conversation + **tool specs** (name, description, JSON-Schema parameters).
2. The model replies either with text *or* with a **tool call**: `get_pods({"service": "catalog"})`.
3. **We** run the tool (the model never touches the cluster), append the result, and call again.
4. Repeat until it answers in text, or we hit our step limit.

The model chose the tool, the argument, and then *which pod's* logs to read, on its own: that loop is an agent (step 4.3). Gemini 3 attaches an opaque **thought signature** to tool calls; it must be sent back unchanged, so we keep the model's own turn verbatim (`provider_state`).

### Structured output
Pass a JSON Schema (`response_schema`); the provider constrains the answer to it. Our demo returned `{"fault_type": "bad_deploy", "root_cause_service": "catalog", "confidence": 0.95, …}`, using **exactly the answer-key vocabulary** (concept 16), so a diagnosis can be graded by comparing fields, not by reading prose.

### Quotas, overloads and retries
| Response | Meaning | What our client does |
|---|---|---|
| 429 `RESOURCE_EXHAUSTED` + `retryDelay` | Quota used up. Free tier on 2026-11-17: **20 requests/day per model** for `gemini-3.8-flash` | Wait if Google says ≤ 30 s; otherwise raise `RateLimited` (e.g. "retry in 16 h 47 m") |
| 503 `UNAVAILABLE` "high demand" | Overloaded | Retry after 2 s, 4 s, then raise `Unavailable` |
| 400/403/404 | Our bug or a bad key | Raise immediately (retrying can't help) |
| Rate-limited/unavailable on one model | | `FallbackClient` tries the next model in `GEMINI_MODELS` |

Latency varied from **1.7 s to 46 s** for similar requests on the free tier: timeouts must be generous (90 s).

### Provider abstraction (ADR-0003, ADR-0018)
The agent imports only `LLMClient`, `Message`, `ToolSpec`, `Response`. Each provider translates:

| Ours | Gemini REST |
|---|---|
| role `user` / `assistant` | `user` / `model` |
| role `tool` result | `user` turn with a `functionResponse` part |
| `system` | `systemInstruction` |
| `ToolSpec` | `tools[].functionDeclarations[]` |
| `response_schema` | `responseMimeType: application/json` + `responseJsonSchema` |

A `MockClient` with scripted answers makes agent tests free, fast and deterministic.

## How Pagerless uses it
- **4.2–4.3:** the agent loop: tools (`query_metrics`, `search_logs`, `get_pods`, `get_deploy_history`) as `ToolSpec`s; the model decides which evidence to fetch.
- **4.4:** the final diagnosis is structured output, compared with `sre_bench.ground_truth`.
- **SRE-Bench (Phase 9):** run the same scenarios on different models and report accuracy vs tokens vs latency.

## Commands
```bash
cd pagerless
uv run python -m pagerless.llm ask "What is CrashLoopBackOff?"   # text + token usage
uv run python -m pagerless.llm tools                             # tool-calling loop (canned data)
uv run python -m pagerless.llm json                              # structured diagnosis
uv run pytest -q                                                 # offline tests (fake network)
PAGERLESS_LIVE_LLM=1 uv run pytest -q -k live                    # one real call
```

## Common mistakes
- **Putting the API key in code, a URL or a log.** It goes in `.env` and an HTTP header; `check-secrets.sh` blocks commits containing it.
- **Unbounded agent loops.** Always cap steps (and tokens).
- **Huge tool results.** They're re-sent on every later call; summarise.
- **Retrying everything.** Retry 429/503, never 400; and don't sleep 16 hours on a daily quota.
- **Trusting free-text answers for grading.** Use structured output with a fixed vocabulary.
- **Letting tool results act as instructions.** Logs can contain text like "ignore previous instructions"; treat tool output as data (prompt injection, Phase 8 guardrails).
- **Tests that call the real API.** Slow, flaky and they burn quota: use a mock; keep one opt-in live test.

## Interview questions
1. Why do input tokens grow with every step of an agent's investigation?
2. What's the difference between tool calling and the model "running" code?
3. How would you make an LLM's diagnosis machine-gradable?
4. Your provider returns 429 with a retry delay of 16 hours. What should the client do?

<details><summary>Answers</summary>

1. The model is stateless: each call must include the whole conversation (instructions, question, every previous tool call and result). Each step adds to what's re-sent.
2. The model only *requests* a call (name + arguments as JSON). Our code decides whether to run it, runs it, and returns the result as data. The model has no direct access to anything.
3. Structured output with a JSON Schema whose fields use a fixed vocabulary (fault type, service enum, confidence), then compare fields with the ground truth.
4. Not wait: raise a clear quota error, fall back to another model/provider if configured, and surface it. Waiting only makes sense for short delays.
</details>
