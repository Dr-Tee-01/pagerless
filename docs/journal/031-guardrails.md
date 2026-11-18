# 031 — Guardrails: when the remediator may act

**Date:** 2026-11-18 · **Roadmap step:** 8.2 · **Branch:** `step/8.2-guardrails` · **Who ran it:** Claude ran every command; all logged below · **LLM:** none

## 🗺 You are here
```
▶ Phase 8: safe remediation → M5
   ✅ 8.1 remediator: four actions, three fences (what it CAN do)
   ✅ 8.2 guardrails: modes, lock, budget, kill switch (whether it SHOULD, now)   ← this entry
      8.3 verify & auto-revert (the agent proposes, the guard decides, health decides if it stays)
      8.4 postmortems
```
**Analogy:** a trainee pilot. Routine corrections alone, anything unusual only after the instructor says "go", one hand on the controls, three corrections an hour at most, and the instructor can say "my aircraft" at any time.

## 🎯 Goal
Distributed locks, rate limits, blast radius, autonomy levels. Done when: unsafe actions are refused and escalated.

## 🧠 Concepts learned
- **Autonomy levels, risk rules, distributed locks (owner-only release), atomic budgets in Lua, kill switches, escalation, rollback memory** → [concepts/33-guardrails.md](../concepts/33-guardrails.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `remediate/guard.py` | `Guard.request(action, target, args, mode)` → done / pending / observed / refused; `approve`, `deny`, `pending`, `pause`, `resume`; risk rules (auto / approve / never); lock (`SET NX PX`, Lua compare-and-delete); budget + cooldown (one Lua script); escalation list; audit `reports/guard.jsonl`; live-page events |
| `remediate/actions.py` | Rollback memory: `pagerless.dev/rolled-back-from` annotation written by every rollback → ⛔; the re-activation guess → ⚠️ (ignores images that ran again) |
| `remediate/__main__.py` | `request … --mode --why`, `pending`, `approve`, `deny`, `escalations`, `pause`, `resume` |
| `ui/page.html` | Cards for guard decisions (✅ ⏳ 👀 🛑, 📣 escalated) |
| `tests/test_guard.py` | 9 tests: modes, risk rules, kill switch beats approvals, fence refusals, budget + cooldown (fake clock), two processes racing for the lock, owner-only unlock, never-rollback |
| `tests/test_remediate.py` | +2: the memory annotation, the refined guess |
| ADR-0033, concept 33 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git checkout -b step/8.2-guardrails`; `grep` Redis use in the correlator and tests; `docker compose ps redis` | Where state can live | local compose Redis up; tests use real Redis DBs (13 = correlator) → guard db 4, tests db 12 |
| 2 | Write `guard.py`, CLI, tests; `uv run pytest -q tests/test_guard.py` | | 8 passed (incl. a real two-thread lock race) |
| 3 | Page card for `guard` events; `uv run pytest -q`; restart the preview server | | 84 passed, 1 skipped |
| 4 | `request scale catalog --replicas 3 --mode auto` | Safe action, auto | ✅ done, 2 → 3 |
| 5 | `request scale catalog --replicas 2 --mode auto`; `approve <id>` | Risky action | ⏳ pending ("scaling DOWN removes capacity") → approved → 🛑 **cooldown**: approval doesn't bypass it |
| 6 | `request restart orders --mode auto`; `pending`; `approve <id>` | 1 replica | ⏳ "only 1 replica: users see a gap" → ✅ done after approval |
| 7 | `uv sync`; two processes at once: `request restart gateway` (A) and `request restart cart` (B) | The lock | B ✅ done, A 🛑 "another remediation is in progress (6c18bff4)" |
| 8 | `request restart gateway --mode auto` | 4th action this hour | 🛑 "action budget used up: 3 actions in the last hour" |
| 9 | `request restart mongo --mode auto` | Outside the fences | 🛑 plan refused by the code fence, escalated |
| 10 | `pause "…"`; `request scale gateway --replicas 3 --mode auto`; `resume` | Kill switch | 🛑 "remediation is paused" |
| 11 | `request drain pagerless-worker --mode auto`; `deny <id>` | Big blast radius | ⏳ plan: cordon + 6 evictions, redis stays → 🛑 denied |
| 12 | `request rollback catalog --mode observe` | What would it do? | 👀 **plan: revision 34 (0.10) → 32 (0.10.2) "needs auto": the bad release, no warning** (the 8.1 restarts made a fresh ReplicaSet) → hole |
| 13 | Add the re-activation guess as ⛔; `request rollback catalog --mode observe` | First fix | 🛑 refused, but the same rule would also refuse the legit rollback after a re-release → wrong |
| 14 | Replace with memory annotation (⛔ never) + guess (⚠️ approve); same request | Second fix | 👀 needs **approve** (⚠️ "revision 33 looks like a rollback away from 0.10.2") |
| 15 | New tests; `uv run pytest -q` | | 87 passed, 1 skipped |
| 16 | `redis-cli -n 4 ZRANGE pagerless:guard:actions 0 -1 WITHSCORES`; `DEL pagerless:guard:actions` | Operator resets the budget for the next demo | 3 entries (catalog, orders, cart) → cleared |
| 17 | `kubectl -n shop set image deploy/catalog catalog=pagerless/catalog:0.10.2` + annotate | A bad release | rolled out 21:28:38 |
| 18 | 40 s later `impact.sh 45`; `request rollback catalog --mode auto` | The real flow | **92 of 443 failed**; ✅ auto rollback 35 (0.10.2) → 34 (0.10) |
| 19 | `kubectl … jsonpath={.metadata.annotations.pagerless\.dev/rolled-back-from}`; `request rollback catalog --mode auto`; `impact.sh 45` | Memory + a confused second rollback | `{"pagerless/catalog:0.10.2": "21:29:26"}`; 🛑 **refused in every mode** (⛔); 0 of 133 failed |
| 20 | `remediate scale catalog 2` (operator path); `kubectl -n shop get deploy …` | Restore | all Deployments at their normal size and image |
| 21 | Live page (`javascript_tool`, screenshot) | Guard cards | ✅ ⏳ 👀 🛑 cards with plans, reasons and 📣 |
| 22 | `remediate verify`; `wc -l reports/guard.jsonl`; `pmset -g batt` | Fences still intact? | ✅ 25/25; 17 decisions; battery 72 % |
| 23 | `./scripts/check-secrets.sh`; commit; merge | | exit 0 |

## 👀 What we observed, and what it means
**Every unsafe request was refused and escalated, each with its reason:** a drain (approval, then denied), a scale-down blocked by the cooldown even after approval, a parallel action blocked by the lock, a 4th action blocked by the budget, `mongo` blocked by the fence, everything blocked by the kill switch, and a rollback to a removed image blocked in every mode. Safe ones ran alone: a scale-up and an automatic rollback that ended a 21 %-error bad release.

**The most valuable finding came from `observe` mode.** Asking "what would you do?" showed the rollback would have redeployed the bad release, with no warning, because restarts had created a fresh ReplicaSet and wiped the pattern my 8.1 warning looked for. Observe mode exists for exactly this: see the decisions before trusting them.

**My first fix was wrong.** I turned the re-activation pattern into a hard refusal, then realised a re-release of an old image produces the same pattern, which would block the *correct* rollback next time. The cluster's history simply can't tell the two apart. So the rule now has two strengths: a memory the remediator writes itself (certain → never), and the pattern (a guess → ask a human).

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Rollback plan pointed at the bad release, marked auto | Restarts create a new ReplicaSet: no revision history, no warning | Rollback memory annotation (never) + guess (approve) |
| First fix would refuse legit rollbacks | Re-releasing an old image also re-activates its ReplicaSet | Guess = approve only; certainty only from our own memory |
| (design) budget slot burned by a request that then lost the lock | Reserve-then-lock order | Lock first, then budget |

## 🤔 Decisions made
- [ADR-0033](../decisions/0033-guardrails.md): modes + risk rules, one lock, 3/hour + 10 min cooldown, kill switch, re-plan on approval, rollback memory in the cluster, the operator CLI stays unguarded.

## ✅ Check your understanding
1. Why is the lock taken before the budget is reserved?
2. A human approves a pending scale-down, but it's refused anyway. Why is that right?
3. Why can't the cluster's revision history alone tell whether an image was "bad"?

<details><summary>Answers</summary>

1. If budget came first, a request that then fails to get the lock would have used one of the 3 hourly slots without acting.
2. The cooldown says "catalog was changed less than 10 minutes ago: wait to see whether that helped". Approval says the action is acceptable, not that it's a good moment. A human who disagrees can still use the operator CLI deliberately.
3. A rollback re-activates an old ReplicaSet with a new number, and so does re-releasing an old image. Both leave the same trace. Only whoever did the rollback knows it was one, so Pagerless writes that down itself.
</details>

## 💼 Interview talking points
- "My SRE agent's actions go through guardrails: per-action autonomy (observe, approve, auto), a Redis lock with owner-only release, an atomic Lua budget of 3 actions an hour with a per-target cooldown, and a kill switch. Every refusal is escalated with a reason."
- "Observe mode caught a real bug: the rollback would have redeployed a bad release, because restarts had erased the pattern my warning relied on. I fixed it by having the remediator write down what it rolled back from, in an annotation on the Deployment."
- "I made a fix that was wrong first: refusing on a heuristic would have blocked the correct rollback next time. Certain information refuses, guesses ask a human."

## ❓ Open questions / revisit later
- Record the runner's / humans' `rollout undo` too (an admission policy can't write; maybe a small controller).
- Per-target locks if the shop grows.
- A real pager (Slack/email) for escalations; approvals from the live page (needs auth).

## ⏭ Next step
8.3 — Verify & auto-revert: the agent proposes an action from its diagnosis, the guard decides, Pagerless checks health afterwards and undoes the action if things got worse.
