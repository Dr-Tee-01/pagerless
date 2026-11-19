# 032 — Verify & auto-revert: the loop closes

**Date:** 2026-11-18/19 · **Roadmap step:** 8.3 · **Branch:** `step/8.3-verify-revert` · **Who ran it:** Claude ran every command; all logged below · **LLM:** Gemini free tier (one closed-loop investigation)

## 🗺 You are here
```
▶ Phase 8: safe remediation → M5 "fixes itself, safely"
   ✅ 8.1 remediator (what it CAN do)
   ✅ 8.2 guardrails (whether it SHOULD, now)
   ✅ 8.3 verify & auto-revert (did it HELP? if not, undo)   ← this entry
      8.4 postmortems
```
**Analogy:** a thermostat. Heat on, wait for the room to warm, measure, and switch it off again if it got worse. Plus a chart note "heating switched on at 21:54" so the next person knows it was never checked, even if the first one went home.

## 🎯 Goal
Closed-loop control, health verification. Done when: a deliberately bad fix gets auto-reverted.

## 🧠 Concepts learned
- **Closed-loop remediation: health before/after, settle time, relative + absolute thresholds, undo, stuck rollouts, crash-safe verification, playbooks** → [concepts/34-closed-loop-remediation.md](../concepts/34-closed-loop-remediation.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `remediate/health.py` | `snapshot()` (gateway 5xx ratio + p95 over 60 s, Prometheus), `compare()` (relative AND absolute thresholds) |
| `remediate/guard.py` | health before → in-flight record → act → settle 60 s → health after → worse: undo in the same lock (`reverted`), can't undo: `failed` + escalate; stuck rollout → undo from the plan; `unverified()` / `resolve()`; `escalate()` for "no action fits" |
| `remediate/actions.py` | `undo()` (scale back, roll back to the previous revision, uncordon), `target_ready()`; rolling back TO a remembered image always removes it from memory; rollout wait 120 s |
| `remediate/playbook.py` | Diagnosis → proposal in code: bad_deploy → rollback, cpu_saturation → scale +1, pod_crash / network / databases / confidence < 0.7 → a human |
| `remediate/closed_loop.py`, `agent/__main__.py` | `python -m pagerless.agent --remediate observe|approve|auto "<alert>"`: investigate (read-only), then playbook → guard |
| `remediate/__main__.py`, `ui/page.html` | `--no-verify`, `resolve`; health before/after and undo shown; ↩️ 🚨 📣 cards |
| Tests | `test_guard.py` +10 (verify/undo, stuck rollout, un-undoable restart, thresholds, playbook, closed loop, dead process, running elsewhere ≠ stale), `test_remediate.py` +1 (memory forgetting) → 97 passed |
| ADR-0034, concept 34 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git checkout -b step/8.3-verify-revert`; read `detectors/prom.py`, `tools/observe.py` | Existing Prometheus helpers | range queries only → `health.py` with instant queries |
| 2 | `python -c "snapshot(60); compare(…)"` | Live health | `rps 9.96, error_ratio 0.0, p95 0.019 s`; 0 → 19 % = worse |
| 3 | `uv run pytest -q` (after verify, undo, playbook, closed loop) | | 94 passed, 1 skipped |
| 4 | Restart the preview server (new card types) | | page reloaded |
| 5 | At 21:39:30 (catalog cooldown): `kubectl -n shop annotate deploy/catalog pagerless.dev/rolled-back-from-`; `request rollback catalog --to-revision 35 --mode approve`; `approve <id>` | **Demo A, first try**: stage a deliberately bad fix | The wait finished at **21:54** (15 min late); approve hung until **22:40**: Kubernetes API `ReadTimeout`, then Redis `TimeoutError` while unlocking |
| 6 | (next session, 05:3x UTC) `pmset -g batt`; `kubectl get nodes` → `TLS handshake timeout`; `uptime`; `docker ps` hangs | What's wrong? | Mac on battery 71 %, load 2.3, **the container VM (OrbStack) unresponsive** |
| 7 | With the user's OK: `osascript -e 'quit app "Docker Desktop"'`; `open -a "Docker Desktop"`; wait for `docker info` | Restart Docker | No such app (the engine is **OrbStack**: `docker context ls`); nothing restarted; Docker had recovered by itself (containers up 41 h / 4 days) |
| 8 | `kubectl -n shop get pods`; catalog image | Damage? | **catalog on 0.10.2 (revision 37) since 21:54: the bad fix applied, verification never ran: ~8 h of errors** |
| 9 | `impact.sh 300`; `remediate rollback catalog --to-revision 36`; 60 s later `impact.sh 60` | Fix it (operator) | 41 of 238 failing → 0 of 337 |
| 10 | Read the memory annotation | | contains **0.10** (written when the bad fix left 0.10) → would block every correct rollback |
| 11 | Code: rollback TO a remembered image always forgets it; in-flight record + `resolve`; tests | Two fixes | 97 passed, 1 skipped |
| 12 | `kubectl annotate … --overwrite 'pagerless.dev/rolled-back-from={"…0.10.2": …}'`; Redis `GET lock/inflight/paused`, `ZCARD actions` | Clean state | memory = 0.10.2 only; guard empty |
| 13 | `annotate … pagerless.dev/rolled-back-from-`; `request rollback catalog --to-revision 37 --mode approve`; `approve <id>` (background) | **Demo A**: the deliberately bad fix | **↩️ reverted**: health before 0.0 % errors, after **24.4 %** → "WORSE … undone automatically"; 0.10.2 (rev 39) → 0.10 (rev 40); 84 s from approval to undo |
| 14 | memory annotation; Redis `GET pagerless:guard:inflight`; 60 s later `impact.sh 60` | After the undo | memory `{"0.10.2": "05:45:33"}`; in-flight cleared; **0 of 749 failed** |
| 15 | `demoB.sh`: at 05:55:40 `set image … 0.10.2` + annotate; 45 s later `python -m pagerless.agent --live --remediate auto "gateway 5xx error rate above 5% for the last minute"` | **Demo B**: the closed loop | 05:56:39 paged; **05:56:55 report `bad_deploy → catalog (release 0.10.2)`, confidence 1.0** (7 tool calls incl. the first ever `search_knowledge`, 15.2 s, flash-lite); playbook → rollback; guard → ⏳ **pending** (⚠️ re-released 0.10.2 looks like a rollback in the history), escalated on the live page; 19 % of requests failing |
| 16 | `remediate approve 45d3141f` (background) | The human step | 05:57:11 → 05:58:23: ✅ **done and verified: gateway errors 21.5 % → 0.0 %**, p95 17 → 12 ms; catalog 0.10 (rev 42); memory `{"0.10.2": …}` |
| 17 | `preview_start pagerless-live` (the app had stopped it overnight); read the page | Live page | 17 cards: the investigation, the report, "⏳ remediation pending … 📣 escalated"; history list kept everything |
| 18 | `./scripts/check-secrets.sh`; commit; merge | | exit 0 |

## 👀 What we observed, and what it means
**The done-when is met:** a deliberately bad fix (rolling catalog back to the error-spike release) took errors from 0 % to 24 %, and the guard undid it by itself 60 s later.

**But the night before showed why "verify after acting" isn't enough on its own.** The first attempt applied the bad fix, and then the machine's container VM froze. The verifying process waited on timeouts for 46 minutes and died. The bad release then served errors for **8 hours**, because the promise "I'll check and undo" lived only in that process's memory. Now the guard writes an in-flight record to Redis *before* acting. Any later request finds a record whose owner is gone and refuses to do anything until a human has checked and resolved it.

**A second bug was hiding in the staging itself.** Rolling back to 0.10.2 wrote "we rolled back FROM 0.10" into the memory. Every future (correct) rollback to 0.10 would then have been refused as "never". A rollback *to* an image is a deliberate choice, so it now always removes that image from memory.

**The loop closes end to end (demo B).** A bad release went out at 05:55:41; 58 s later the agent was paged, 16 s after that it had the right diagnosis with confidence 1.0, the playbook proposed a rollback, and the guard asked a human (the history can't tell a re-release from a rollback, journal 031). After approval the rollback was applied and **verified**: errors 21.5 % → 0.0 %, so it stayed. From release to verified fix: 2 min 42 s, of which ~20 s was waiting for me to approve. With a fresh release (no reused ReplicaSet) the same loop runs fully automatically, as in journal 031.

**Side note: the agent used the knowledge base for the first time**, searching for its error message ("pricing rule not found for product"). In the whole 7.2 eval it never had. It did so when the log line was an unfamiliar error text.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| A bad fix stayed live for 8 h | The container VM froze; the verifier died; verification state was only in memory | In-flight record in Redis, refuse + escalate until `resolve` |
| Memory said the GOOD image was bad | Every rollback recorded what it left, including deliberate ones | Rolling back TO an image removes it from memory |
| `osascript quit app "Docker Desktop"` did nothing | The engine is OrbStack | `docker context ls` first |
| The Mac stalled on battery (again) | Sleep / throttling on battery (journal 023) | Keep it plugged in |

## 🤔 Decisions made
- [ADR-0034](../decisions/0034-verify-revert.md): gateway health before/after with settle time, relative + absolute thresholds, undo in the same lock, in-flight record, memory forgetting, a code playbook, `--remediate`.

## ✅ Check your understanding
1. Why does the guard wait 60 s before measuring "after"?
2. The process crashes right after changing catalog. What happens on the next request?
3. Why does the playbook (code) choose the action instead of the LLM?

<details><summary>Answers</summary>

1. The rollout takes seconds and metrics are scraped every 30 s; measuring at once would mostly see the old pods. Waiting, then using the next 60 s, judges only the new state.
2. It finds an in-flight record whose id doesn't hold the lock, so the process died before verifying. It refuses, escalates "an earlier action was never verified, check catalog", and keeps refusing until a human runs `resolve`.
3. Text the LLM reads (logs, events) could try to steer it. If the LLM can only produce a diagnosis, the worst an injection can do is a wrong diagnosis, which the guard and verification catch. Actions and their arguments come from fixed, tested code.
</details>

## 💼 Interview talking points
- "Every automated fix is verified: gateway error ratio and p95 before and after, with a settle time and thresholds that are both relative and absolute. If it got worse, it's undone in the same lock. A deliberately bad rollback took errors from 0 to 24 % and was reverted in 84 seconds."
- "The real lesson came from a failure: my verifying process died after making a change, and the bad state stayed for 8 hours. Now there's a durable in-flight record, and the system refuses to act again until a human has checked."
- "The LLM only diagnoses; a small playbook in code maps diagnoses to actions. Prompt injection can't choose what gets done."

## ❓ Open questions / revisit later
- A watchdog that verifies stale in-flight actions by itself (instead of only refusing).
- Health beyond the gateway (Kafka consumer lag for orders/payment).
- Shorter time-to-undo (30 s windows) vs false alarms.

## ⏭ Next step
8.4 — Postmortems: write a blameless postmortem for every resolved incident (timeline from the agent's trail + guard decisions) and feed it back into the knowledge base.
