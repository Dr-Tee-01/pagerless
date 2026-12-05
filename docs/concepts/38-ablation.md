# 38 — Ablation studies: change one thing, measure on the same exam, keep controls

## In one sentence
An **ablation** compares versions of a system that differ in **exactly one** change, on the **same** test cases, with **controls** that the change could break, and reports the difference **with intervals**, so you know what helped and by how much.

## Analogy: testing a new fertiliser
| Ablation (step 9.3) | Garden |
|---|---|
| v1 vs v2 prompt | Old vs new fertiliser |
| Same 7 scenarios, 3 runs each | Same plants, same beds, same season |
| Partition scenarios as controls | Plants that were already healthy: does the new fertiliser hurt them? |
| One change per version | Don't also change the watering, or you won't know which helped |
| 95 % intervals | One tall plant proves nothing |

## How Pagerless does it
- **Find the pattern first** (journal 035): the agent named the right service but confused delay with partition (3/3) and delay with CPU (4/6). Read the agent's evidence, not just the grade: it said "*intermittent* connectivity" and still answered "partition".
- **Fix with general domain rules**, never scenario hints: "a cut path fails nearly every call; a slow path lets most succeed and times out some", "CPU starvation = usage at the limit and throttling above its own baseline". A test rejects answer-key words in the prompt.
- **Same exam:** `bench new … <scenarios>` builds a seeded plan over the weak scenarios + controls; `bench compare v1=<id> v2=<id>` compares only scenarios both versions ran.
- **One variable:** a second problem appeared during the v2 runs (a cleanup rollback read as a new release). It goes into v3, not v2.

## What the real ablation showed (journal 036)
- v1 → v2 on 7 scenarios: **43 % → 67 %**, delays 2/9 → 7/9, but the intervals overlap (24–63 vs 45–83): likely better, not proven.
- The controls caught a side effect: v2 called real cuts "latency". v3 fixed the clear cuts (4/4) but missed one delay; v2 vs v3 is noise at n = 8.

## Common mistakes
- Re-running only the scenarios you fixed: a rule that helps delays could make real partitions look like delays.
- Changing two things at once.
- Tuning the prompt on the exact runs you report (overfitting); the rules must make sense without knowing the scenarios.
- Calling 2 more right answers out of 21 an improvement (intervals!).

## Interview questions
1. Why include partition scenarios when the fix targets delays?
2. You found a second bug mid-experiment. Why not fix it now?
3. v2 scores 15/21 and v1 9/21. What can you claim?

<details><summary>Answers</summary>

1. The new rule changes how timeouts are interpreted; real partitions also produce timeouts. Controls catch a fix that moves errors around instead of removing them.
2. Then v2 would differ from v1 in two ways and you couldn't attribute the gain. Make it v3, compared against v2.
3. Compute intervals: 71 % (50–86) vs 43 % (24–63) overlap a little, so "likely better on these scenarios", with per-scenario detail showing where; more runs would settle it.
</details>
