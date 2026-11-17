# 20 — Agent loops: hypotheses, evidence, limits, and a report you can grade

## In one sentence
An **agent** is a loop where a model repeatedly chooses a tool, reads the result and decides what to check next, until it can answer; a good one follows a **method** (scope → recent changes → resources → logs → dependencies), works inside **hard limits** (steps, tokens), keeps an **evidence trail**, and ends with a **structured report** that can be graded.

## Analogy: an emergency-room doctor
| Agent | Doctor |
|---|---|
| Alert ("gateway 5xx > 5%") | The complaint ("chest pain"), not the diagnosis |
| System prompt: topology + method | Medical training: anatomy + a standard examination order |
| Tool call | Ordering a test (blood work, X-ray) |
| Tool result | The lab result: evidence, not orders |
| Step cap / token budget | Limits on tests and time per patient |
| Evidence trail | The patient's chart |
| Ruled-out list | Differential diagnosis: "not a heart attack because…" |
| Final structured report | The diagnosis code on the discharge form |
| Old evidence from a previous incident | Last week's X-ray of a different injury |

## How it works

### The loop
```
history = [alert]
repeat up to max_steps:
    response = model(history, tools)
    if no tool calls: break                       # the model thinks it knows enough
    for each call: result = run(call)             # read-only, capped, errors as data
    history += [response, results]
    if input tokens > budget: break
final = model(history + ["write the report"], tool_choice="none", schema=REPORT)
```
- **Two phases:** gather evidence freely, then one **final call with tools disabled and a JSON Schema**, so a stopped investigation still produces a gradable answer.
- **Validate the report:** the vocabulary fields (`fault_type`, `root_cause_service`) are checked in code; confidence is clamped to 0–1.
- **Limits are not optional:** our investigations used 8–11 model calls and **32 k–55 k input tokens** each; without a cap a confused model loops until the quota or the budget runs out.

### A method beats cleverness
The system prompt gives the agent the shop's **topology** (who calls whom, timeouts) and an **order of checks**:
1. Scope the impact (which service, which status, since when)
2. Recent changes (deploy history): the #1 cause of incidents
3. Pods and events (crashes, OOMKilled, not ready, kills)
4. Logs of the suspect (ERROR first)
5. Follow dependencies down before blaming (cart failing because of catalog; catalog failing because of the path to MongoDB)

It also teaches **distinguishing features**, the knowledge a junior SRE lacks: *slow-but-successful calls = latency; nothing gets through = partition*. Adding that one sentence turned a wrong `network_latency` into a correct `network_partition` (journal 018).

### Evidence has a time
Tools look back 15–30 minutes by default; our scenarios were 4–7 minutes apart. In one run the agent quoted MongoDB timeouts from the **previous** incident as evidence for the current one: the right answer for partly wrong reasons. Defences:
- The agent: focus on 5–10 minute windows and check *when* each error happened.
- The benchmark: gaps between runs longer than the tools' look-back windows (and grading evidence, not only the label, in Phase 9).

### Tool data shapes reasoning
The agent said a release went out "138 minutes ago" because our tool reported the ReplicaSet's creation time, and Kubernetes **reuses** a ReplicaSet when the same template is rolled out again. Fixing the tool (`rollout.last_change_s_ago`, `previous_image`) fixed the reasoning. **When an agent is wrong, check what you showed it before blaming the model.**

## How Pagerless uses it
- `python -m pagerless.agent "<alert>"` runs one investigation and saves the full trail to `pagerless/reports/`.
- **4.4:** an eval script injects a scenario, waits, runs the investigation and compares `fault_type` / `root_cause_service` with `sre_bench.ground_truth`.
- **Phase 6:** detectors write the alert automatically instead of us.

## Common mistakes
- **No step/token cap.**
- **Free-text conclusions** (ungradable) or trusting the model's JSON without validation.
- **Letting tool output steer the agent** (prompt injection): rules say tool results are data.
- **Putting answers in the prompt:** the prompt may contain the *vocabulary* and *domain knowledge*, never the scenario list (a test checks for leaks).
- **Grading only the label:** a correct label can rest on wrong evidence (contamination).
- **Blaming the model for a tool's misleading field.**

## Interview questions
1. Why does the investigator end with a separate call that disables tools and forces a JSON Schema?
2. Your agent names the right root cause, but its evidence comes from a previous incident. Why does that matter, and how do you prevent it?
3. What's the difference between giving the agent domain knowledge and leaking the answer?
4. Name two hard limits every agent loop needs, and why.

<details><summary>Answers</summary>

1. So every investigation, even one stopped by a limit, ends in a machine-gradable answer in a fixed vocabulary; with tools disabled the model can't keep exploring instead of answering.
2. It would fail on a real incident without that coincidence, and it inflates benchmark accuracy. Prevent it with time-scoped queries (the agent checks when evidence happened) and with gaps between scenarios longer than the look-back windows; grade the evidence too.
3. Domain knowledge is true for every incident (topology, "partition = calls fail, latency = calls succeed slowly", the vocabulary). Leaking is anything specific to the injected fault (scenario names, which service was targeted, the answer key).
4. A step cap (a confused model loops forever) and a token budget (cost and context grow with every step because the whole history is re-sent). Also a wall-clock timeout in production.
</details>
