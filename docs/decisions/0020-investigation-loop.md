# 0020 — Investigation loop: method-driven prompt, hard limits, final structured report

**Date:** 2026-11-17 · **Status:** Accepted

## Context
The agent must turn a symptom-only alert into a root-cause report graded against `sre_bench.ground_truth`, on a free-tier model (Gemini 3.1 Flash-Lite, ~2-17 s per call), without leaking the answer key.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Loop | **Plain tool-calling loop (gather) + one final call with `tool_choice="none"` and a JSON Schema** | Agent frameworks (LangGraph etc.); planner/executor split | Few lines, fully visible; the final call guarantees a gradable answer even when a limit stops gathering |
| Guidance | **System prompt with topology, a 6-step method, distinguishing features (latency vs partition), time-window rule; vocabulary in the schema** | No method ("you're an SRE, figure it out"); few-shot examples of our scenarios | A method generalises; examples of our own scenarios would leak the answers |
| Limits | **max_steps 10, max_input_tokens 200 k; the report call always runs** | Unlimited | Free-tier quota and token growth (32-55 k input tokens per investigation) |
| Validation | **Vocabulary checked in code; confidence clamped** | Trust the model | Graders depend on exact fields |
| Model switching | **Sticky FallbackClient** (stay on the model that answered) | Fall through per call | Gemini 3 thought signatures may not be accepted by another model mid-conversation |
| Output | **Full trail (steps, notes, tokens, models, timing) saved to `pagerless/reports/` (git-ignored)** | Print only | 4.4 and SRE-Bench grade from it |

## Decision
`pagerless/src/pagerless/agent/{prompts,investigate,__main__}.py`; `python -m pagerless.agent "<alert>"`. Runner gained `--observe` (also sets the Chaos Mesh `duration`) so faults last through an investigation.

## Consequences
- ✅ Live: bad_deploy, network_latency and network_partition each diagnosed correctly at least once (4 runs, journal 018).
- ⚠️ Evidence contamination between closely spaced scenarios: the eval must space runs beyond the tools' look-back windows, and SRE-Bench should grade evidence, not only labels.
- ⚠️ Investigations hit the 10-step cap in 3 of 4 runs: tune per model; stronger models may need fewer steps.
- ⚠️ Free-tier latency (45-174 s per investigation) limits MTTD comparisons to the same model/tier.
- ⚠️ The prompt is part of the system under test: changing it changes benchmark results (version it with the results).
