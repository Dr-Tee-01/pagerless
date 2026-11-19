# 033 — Postmortems: every incident written down, and remembered

**Date:** 2026-11-19 · **Roadmap step:** 8.4 · **Branch:** `step/8.4-postmortems` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier (4 narrative calls, 3 embeddings)

## 🗺 You are here
```
✅ Phase 8: safe remediation → 🎯 M5 "fixes itself, safely" reached
   ✅ 8.1 remediator · ✅ 8.2 guardrails · ✅ 8.3 verify & auto-revert
   ✅ 8.4 postmortems   ← this entry
▶ Phase 9: SRE-Bench (next): the numbers
```
**Analogy:** an aircraft incident report. The flight recorder gives the timeline, measured altitude loss gives the impact, the report blames checklists, not pilots, and the next crew trains on it.

## 🎯 Goal
Auto-written postmortem stored + fed back to RAG. Done when: a postmortem is generated for every resolved incident.

## 🧠 Concepts learned
- **Blameless postmortems, facts from records vs prose from a model, measuring customer impact, knowledge-base admission** → [concepts/35-postmortems.md](../concepts/35-postmortems.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `postmortem/build.py` | `impact_window()` (gateway 5xx run > 1 % from Prometheus), `facts()` (timeline etc. from records), `narrative()` (1 LLM call, blameless prompt, JSON schema, template fallback), `render()` (Markdown; tables from facts), `kb_text()` |
| `postmortem/__init__.py` | `write()` → `reports/postmortems/<start>-<id>.md` + KB (only with an investigation); `on_end()` = the guard's hook |
| `postmortem/__main__.py` | `list`, `write <id> [--report] [--no-llm] [--no-kb]` |
| `remediate/guard.py` | `Decision.ref` + `ended`; `on_end` hook for done/reverted/failed (a failing hook never changes a decision) |
| `remediate/closed_loop.py`, `agent/__main__.py` | report saved first, its path passed as `ref`; the decision saved into the report |
| `kb/store.py` | `add_postmortem()`, kind `postmortem` in the default search kinds |
| `tests/test_postmortem.py` | 12 tests: ordered timeline, prose vs numbers, LLM fallback, linked report, hook endings, failing hook, duration wording, "no errors", KB admission |
| ADR-0035, concept 35 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git checkout -b step/8.4-postmortems`; read `kb/store.py`, `agent/investigate.py`, `llm/mock.py` | What to build on | `add_report` (kind incident), `KB_KINDS`, MockClient scripts |
| 2 | Link decisions to reports, hook, builder, CLI, tests; `uv run pytest -q tests/test_postmortem.py` | | 9 passed |
| 3 | `python -m pagerless.postmortem list` | Ended decisions | 6 (none linked: before `ref` existed) |
| 4 | `postmortem write 45d3141f --report reports/20261119T055655Z.json` | The real closed-loop incident | Written + `postmortem#45d3141f` in the KB; **but the prose said "a 31-second period of elevated 5xx errors"** (the 31 s was page → action; the timeline also lacked the health check) |
| 5 | `impact_window()` + clearer field names + system-prompt rule; tests | Measure what customers saw | 10 passed |
| 6 | `impact_window(…)` on 3 incidents | Live check | closed loop 05:56:09–05:58:09 ✅; bad fix: **empty** (errors came AFTER the request) |
| 7 | Look forward from the page when it's clean | | bad fix 05:44:43–05:46:28 ✅; but the 21:25 scale-up got a window at **21:29** (another incident) |
| 8 | `range_query(…)` raw points around 21:25 | Why? | **0 points within 2 min**: no 5xx → no series → the ratio had gaps |
| 9 | `or vector(0)`, anchor must be ≤ 60 s from the page, "no errors" stated explicitly; tests | | all three windows right; 108 passed |
| 10 | `rm` the old file; `postmortem write 45d3141f --report …` | Rewrite | **Customers saw errors 05:56:10–05:58:10 (~2 min, peak 22 %) · Pagerless paged → done 91 s**; timeline merges metrics + records |
| 11 | `kb search "catalog 500 errors right after a new release…"`; same with `KB_KINDS=runbook` | Fed back to RAG? | Postmortem first (0.787); 0 postmortems in eval mode |
| 12 | `remediate request scale gateway --replicas 3 --mode auto`; `remediate scale gateway 2` | Automatic on every ending? | ✅ verified, and `20261119T0603-c0e63e82.md` written by the hook; "Customers saw no errors" |
| 13 | Scale wording, "request → done", KB only with an investigation; tests | | 109 passed |
| 14 | `postmortem write c0e63e82 --no-llm`; `postmortem write 0f7612be`; `postmortem list` | The reverted bad fix | Status "fix reverted"; timeline request → approved → applied → errors → worse → undone → errors end; kept out of the KB |
| 15 | Footer fix; `uv run pytest -q` | | first 5 failed (a string followed by `(…)`: Python called the string) → `+` → 109 passed |
| 16 | `./scripts/check-secrets.sh`; commit; merge | | exit 0 |

## 👀 What we observed, and what it means
**The interesting failure was in the facts, not the model.** I gave the LLM a field called `duration_s` (page → end of the action, 31 s) and it wrote, fluently and confidently, that customers saw errors for 31 seconds. They saw them for about 2 minutes. The model did nothing wrong: the fact was ambiguous. Now the postmortem measures what customers felt (Prometheus), names each duration for what it is, and the prompt says which is which.

**The second bug was the same one as step 6.1.** A ratio of "errors / requests" has no data when there are no errors, because the error series doesn't exist. So "the point nearest to the page" jumped to the next incident. `or vector(0)` again. Every time a query divides by something, ask what happens when the numerator is empty.

**The knowledge base now learns from incidents**, and only from incidents. A later investigation searching "catalog 500 errors right after a new release" finds last night's postmortem first. Manual demo actions get a file but stay out, and evals never see any of it.

**🎯 M5 reached: "fixes itself, safely".** The agent diagnoses; a playbook proposes; the guard decides (autonomy, lock, budget, kill switch); the action runs inside three fences; health is verified and a worse state is undone; and a postmortem is written and remembered.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Postmortem said errors lasted 31 s (really ~2 min) | An ambiguous fact (page → action duration) | Measure customer impact from Prometheus; explicit field names; prompt rule |
| Impact window empty for the bad fix | Errors started after the request | Look forward up to 2 min past the end |
| Impact window from the wrong incident | No 5xx → no series → gaps; nearest point = nearest error | `or vector(0)`; anchor ≤ 60 s from the page |
| `TypeError: 'str' object is not callable` | `"…" (x if … else …)` without `+` | Add the `+` |
| Postmortem for a manual scale-up in the KB | Not every action is an incident | KB only with an investigation |

## 🤔 Decisions made
- [ADR-0035](../decisions/0035-postmortems.md): hook on every ending, facts in code, impact from metrics, one LLM call with fallback, Markdown + KB, admission rules.

## ✅ Check your understanding
1. Why are the timeline and impact tables rendered by code, not written by the LLM?
2. Why did the impact window once point at a different incident?
3. Why is a postmortem for a manual scale-up kept out of the knowledge base?

<details><summary>Answers</summary>

1. Times and numbers must be exact; a model may round, rephrase or misread them (as it did with "31 s"). Code renders them from records; the model only explains.
2. The error ratio had no data points when there were no errors (the 5xx series didn't exist), so the closest point to the page was the next incident's first error. `or vector(0)` makes the series continuous.
3. It wasn't an incident: no alert, no diagnosis. The agent searches the KB for similar incidents, so filling it with non-incidents teaches it noise.
</details>

## 💼 Interview talking points
- "Every remediation that ends produces a blameless postmortem automatically: times, actions and customer impact come from records and Prometheus; an LLM writes only the summary and lessons, with a template fallback."
- "The best bug: I gave the model a field called duration_s and it wrote 'errors lasted 31 seconds'. They lasted two minutes. The fix wasn't the prompt; it was measuring customer impact properly and naming facts unambiguously."
- "Postmortems feed back into the agent's knowledge base, so the next investigation of a similar alert finds last night's incident first. They're excluded from evals so the benchmark measures diagnosis, not memory."

## ❓ Open questions / revisit later
- Customer impact beyond the gateway (checkout via Kafka, notifications).
- Postmortems for incidents a human fixed (escalated ones): needs a "resolved by human" record.
- Measure whether postmortems in the KB improve accuracy on a held-out set (Phase 9).

## ⏭ Next step
9.1 — Phase 9, SRE-Bench: a benchmark of many injected failures with MTTD, MTTR and root-cause accuracy.
