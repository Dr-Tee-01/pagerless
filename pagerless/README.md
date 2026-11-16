# pagerless/ — the AI SRE itself

The product: detects problems, finds root causes, fixes them safely, writes postmortems.

| Module | Phase |
|---|---|
| `llm/` (swappable LLM client, ADR-0003) | 4.1 |
| `agent/` + `tools/` (investigation loop) | 4.2–4.3, 7 |
| `detectors/` (ML anomaly detection) | 6.1–6.3 |
| `correlator/` (alerts → incidents) | 6.4 |
| `remediator/` (safe actions + guardrails) | 8 |
| `postmortem/` | 8.4 |
