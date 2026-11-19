# 0034 — Verify & auto-revert: gateway health before/after, undo in the same lock, a durable in-flight record, a code playbook

**Date:** 2026-11-19 · **Status:** Accepted

## Context
Step 8.3: after every action, check health and undo if worse. Done when a deliberately bad fix is reverted automatically. Also: let the agent's diagnosis lead to an action (closing the loop for M5).

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Health signal | **Gateway 5xx ratio + p95 (what users feel) + target pods Ready** | Every service's metrics; the agent re-investigating | Simple, hard to argue with, no LLM quota |
| Timing | **Settle 60 s, then judge the next 60 s** | Measure immediately | Scrape interval 30 s; windows must only contain the new state |
| Thresholds | **Relative AND absolute** (errors ≥ 1 % and > 2× / +2 pt; p95 ≥ 0.5 s and > 1.5× / +0.3 s) | Relative only | Noise at tiny values isn't "worse" |
| Undo | **Inside the same lock, not counted against the budget**; restart = can't undo → escalate | A new guarded request | Nothing may slip in between; restoring isn't a new risk |
| Stuck rollout | **TimeoutError → undo from the recorded plan** | Wait forever | Crash-on-start releases never become Ready |
| Crash safety | **In-flight record in Redis; stale → refuse + escalate until `resolve`** | In-process only; auto-revert by a watchdog | Found live: a dead verifier left a bad release for 8 h; when we know least, ask |
| Rollback memory | **Going TO an image always removes it from memory** (operator, approval, undo) | Only on undo | The staged bad fix wrote the good image into memory, which would block every future correct rollback |
| Choosing actions | **Playbook in code from (fault_type, service, confidence)** | The LLM names the action | Prompt-injection can't pick actions or arguments; testable |
| Integration | **`python -m pagerless.agent --remediate observe|approve|auto`**: investigate as the read-only identity, then mint the remediator's token for the proposal only | A remediation tool the LLM calls | The LLM never holds write tools |

## Consequences
- ✅ Tests: worse → undone; better → kept; stuck rollout → undone; worse restart → escalated; dead process → refuse until resolved.
- ⚠️ The gateway view can miss a service the gateway doesn't call (orders' Kafka consumers).
- ⚠️ 60 s + 60 s means a bad fix hurts users for about 2 minutes before it's undone.
- ⚠️ Network faults and databases always go to a human: none of our four actions fixes them.
