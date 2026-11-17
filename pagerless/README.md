# pagerless/ — the AI SRE itself

The product: detects problems, finds root causes, fixes them safely, writes postmortems.

| Module | Phase |
|---|---|
| `llm/` (swappable LLM client, ADR-0003/0018): Gemini REST, mock, fallback chain ✅ | 4.1 |
| `agent/` + `tools/` (investigation loop) | 4.2–4.3, 7 |
| `detectors/` (ML anomaly detection) | 6.1–6.3 |
| `correlator/` (alerts → incidents) | 6.4 |
| `remediator/` (safe actions + guardrails) | 8 |
| `postmortem/` | 8.4 |

## Use it
```bash
cd pagerless
uv run python -m pagerless.llm ask "What is CrashLoopBackOff?"   # also: tools, json
uv run pytest -q                                                 # offline; PAGERLESS_LIVE_LLM=1 … -k live for one real call
```
Settings live in the repo-root `.env` (copy `.env.example`): `LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODELS`.
