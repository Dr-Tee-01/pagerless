# 35 — Blameless postmortems: facts first, then words

## In one sentence
After every incident, write down **what happened, when, what it cost customers, why, and what to change**, about systems, not people. Pagerless writes one automatically: the **facts come from records** (its own trail, the guard's decisions, Prometheus), and the **LLM only writes the prose** around them.

## Analogy: an aircraft incident report
| Postmortem | Aviation |
|---|---|
| Timeline from records | The flight recorder, not anyone's memory |
| Customer impact from metrics | Measured altitude loss, not "it felt like a lot" |
| Blameless | "The checklist allowed X", not "the pilot did X" |
| Action items owned by systems | "Change the checklist", "add a warning light" |
| Fed back into the knowledge base | The next crew's training material |

## How Pagerless does it (`pagerless/postmortem/`)
1. **When**: the guard's `on_end` hook fires whenever a remediation ends: done, reverted or failed.
2. **Facts** (`facts()`), all from records:
   - the alert, the page time and the diagnosis (the agent's report and trail);
   - what the guard did, approvals, the plan, health before/after, the undo (the decision);
   - **when customers saw errors** (`impact_window()`): the gateway's 5xx ratio from Prometheus, the run above 1 % around the page, ±1 min.
3. **Narrative** (`narrative()`): one LLM call with the facts as JSON and blameless rules. It returns summary, root cause, went well / badly, action items. If the LLM fails or has no quota, a plain template takes over: a postmortem must exist anyway.
4. **Render**: the tables (impact, timeline) come from the facts, so the model can't change a time or a percentage.
5. **Store**: `reports/postmortems/<start>-<id>.md`, and a short version in the knowledge base (kind `postmortem`), only when an investigation stands behind it. Evals keep `KB_KINDS=runbook`.

## Two traps found while building it
- **The LLM misread a duration.** The facts had `duration_s` = page → end of action (31 s), and the prose said "a 31-second period of errors"; customers had ~2 minutes. Fix: measure the real customer impact from Prometheus, name every duration for what it is (`pagerless_paged_to_done_s`), and tell the model which is which. *Ambiguous facts produce confident wrong prose.*
- **A ratio with gaps.** With zero 5xx the error series doesn't exist, so the ratio has no points exactly when things are fine, and "the nearest point to the page" was the nearest *error* (from another incident). Fix: `or vector(0)`, and refuse to anchor on a point more than 60 s from the page.

## Why blameless
People hide what they fear being blamed for, and hidden information is what causes the next incident. A blameless review asks: what did the system let happen, and what did the people (or the agent) know at the time? Here that also covers Pagerless itself: "the guard needed a human because the history couldn't tell a rollback from a re-release" is a finding about a system, not a fault.

## Common mistakes
- Writing it days later from memory (times are wrong, causes are guessed).
- Letting a model write numbers it wasn't given (or numbers that are easy to misread).
- Action items like "be more careful" (not owned, not checkable).
- Never reading them again (here: they're searchable by the agent).
- Feeding non-incidents (a manual scale-up) into the knowledge base: it learns noise.

## Interview questions
1. Why build the timeline in code instead of letting the LLM write it?
2. Where does "customers saw errors for 2 minutes" come from, and why not from the alert time?
3. What makes an action item good?

<details><summary>Answers</summary>

1. Times and numbers must be exact and checkable; a model can rephrase, round or invent them. Code renders them from records; the model adds explanation and judgement around them.
2. From the gateway's error ratio in Prometheus, the run of minutes above 1 % around the page. The alert fires after a threshold has been crossed for a while, and the page time measures Pagerless, not the customer.
3. It names a system or team that owns it, is specific and checkable ("release pipeline: canary analysis on catalog"), and addresses why the problem reached customers or why it took long to fix.
</details>
