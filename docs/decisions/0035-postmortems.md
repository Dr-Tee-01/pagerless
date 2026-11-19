# 0035 — Postmortems: written on every ended remediation, facts from records, prose from one LLM call, fed to the KB

**Date:** 2026-11-19 · **Status:** Accepted

## Context
Step 8.4: a postmortem for every resolved incident, stored and fed back to RAG (step 7.2).

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Trigger | **Guard hook `on_end` for done / reverted / failed** (+ CLI for older ones) | A cron job; manual | Every ending gets one, at once; a failing hook never changes a decision |
| Link | **`Decision.ref` = the investigation report path**, saved before acting | Match by time | Exact; approvals in another process keep it (pending JSON) |
| Facts | **Code** from the trail, the guard's decision, Prometheus | The LLM summarises raw logs | Exact times and numbers; nothing invented |
| Customer impact | **Gateway 5xx ratio run > 1 % around the page** (`or vector(0)`, ±1 min) | Page time → end of action | The page measures Pagerless, not customers (found live: "31 s" vs ~2 min) |
| Prose | **One LLM call, JSON schema, blameless system prompt; template fallback** | Template only; LLM only | Readable lessons, but a postmortem even without quota |
| Storage | **Markdown in `reports/postmortems/`** (git-ignored) + KB chunk `postmortem#<id>` | MongoDB only; git | Readable files; searchable by the agent; shop data stays out of git |
| KB admission | **Only with an investigation behind it**; off in evals (`KB_KINDS=runbook`) | Everything | Manual actions aren't incidents; evals must not read past answers |

## Consequences
- ✅ Real incident `45d3141f`: customers saw errors 05:56:10–05:58:10, Pagerless paged → verified 91 s; the KB returns it first for a similar query (0.787), and not in eval mode.
- ✅ The reverted bad fix's postmortem tells its story from records alone.
- ⚠️ Impact is gateway-only (Kafka consumers aren't covered) and ±1 min.
- ⚠️ The LLM still writes judgement ("went badly"): it can be wrong; it's labelled as LLM prose.
