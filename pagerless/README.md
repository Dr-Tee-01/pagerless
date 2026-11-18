# pagerless/ — the AI SRE itself

The product: detects problems, finds root causes, fixes them safely, writes postmortems.

| Module | Phase |
|---|---|
| `llm/` (swappable LLM client, ADR-0003/0018): Gemini REST, mock, fallback chain ✅ | 4.1 |
| `tools/` (5 read-only tools as ServiceAccount `pagerless-agent`, ADR-0019) ✅ | 4.2 |
| `agent/` (investigation loop, ADR-0020; first eval, ADR-0021) ✅ | 4.3–4.4 (chat in 7) |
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

Try a tool exactly as the agent sees it: `uv run python -m pagerless.tools get_pods '{"service": "catalog"}'` (`list` shows all five).

Run an investigation (spends ~10 free-tier requests): `uv run python -m pagerless.agent "gateway 5xx error rate above 5% for the last minute"`; the full trail is saved to `pagerless/reports/`.

Its accuracy is measured from the grader side, never from here: `cd chaos/runner && uv run python -m runner eval --runs 10` (journal 019). Run evals from a clean checkout and never edit `src/` while one runs.
