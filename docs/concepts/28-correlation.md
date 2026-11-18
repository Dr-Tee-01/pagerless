# 28 — Correlation: many alerts → one incident, with ranked suspects

## In one sentence
A **correlator** groups alerts that belong to the same problem into one **incident** (by time, using a sliding window kept in Redis) and ranks **suspects** using the **dependency graph**: problems flow upward, so when a service and something it depends on both look broken, the dependency is the likelier cause.

## Analogy: the emergency dispatcher
| Correlator | Dispatcher |
|---|---|
| Alerts from 3 detectors | Calls from neighbours, a smoke sensor, a passer-by |
| Time grouping (5 quiet minutes closes an incident) | Calls about the same street within minutes = one fire |
| Dependency graph | The street map: which building feeds which |
| Victim rule | "The shop next door is full of smoke, but the fire is in the bakery that shares its wall" |
| Mentions ("connecting to redis") | A caller who says "it's coming from the bakery" |
| Ranked suspects | "Most likely the bakery, then the shop" |

## How it works (pagerless/correlator/)
1. **One alert shape** for all detectors: `(t, source, service, what, mentions)`.
2. **Grouping in Redis**: the open incident is a **sorted set** (score = time). A new alert joins it if it comes within 5 minutes of the incident's last alert, else a new incident opens. Sorted sets make "alerts since t" (`ZRANGEBYSCORE`) and "forget before t" (`ZREMRANGEBYSCORE`) single commands; a pipeline applies each update in one round trip. Redis keeps the state across restarts and, later, between several correlator copies.
3. **Ranking**: evidence per service = distinct (detector, signal/pattern) + 2 per finding that names it; × 0.3 if something it depends on also has evidence (probably a victim); × (1 + 0.25 · depth) (further down the chain = more likely the origin).
4. **Grading** (runner `incident-eval`): per fault, how many incidents (ideal 1), whether the top suspect is the root-cause service; incidents with no fault are false.

## What we measured (journal 026)
- Redis outage: **91 alerts → 1 incident, suspect #1 redis** (82.5 vs gateway 4.5).
- This morning's 9 faults: **360 alerts → 9 incidents; 7/9 faults detected (the forest alone: 2/9), none split, top suspect right 5/9**, 3 incidents with no fault in the answer key (a real rollout).

## Common mistakes
- **Counting alerts as evidence**: a service with many routes produces many log patterns and wins by volume (gateway did). Weigh by kinds of evidence, not quantity.
- **Ignoring topology**: the front door (gateway) is always loudest because everything passes through it.
- **A window too long** merges separate faults (two bad deploys 10 min apart became one incident); too short splits one fault into many.
- **Treating the ranking as the answer**: it's a ranked list for the investigator (Phase 7's agent), not a verdict.

## Interview questions
1. Why does the correlator penalise a service whose dependency also alerts?
2. Why a Redis sorted set for the open incident?
3. Your correlator merged two faults 10 minutes apart into one incident. What would you change, and what's the cost?

<details><summary>Answers</summary>

1. Failures propagate upward: if Redis is down, cart and gateway fail too. When a service and one of its dependencies both look broken, the dependency is more likely the origin and the service a victim.
2. It keeps alerts ordered by time, so "alerts in the last 5 minutes" and "drop old alerts" are single operations; Redis persists state across restarts and can be shared by several correlator instances, with atomic updates.
3. A shorter quiet window, or also split on topology (unrelated services → separate incidents). Shorter windows risk splitting one long, intermittent fault into several incidents: the trade-off is merge errors vs split errors.
</details>
