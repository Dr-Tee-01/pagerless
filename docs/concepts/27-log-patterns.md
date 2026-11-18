# 27 — Log patterns: templates (Drain), new patterns and frequency spikes

## In one sentence
Group thousands of log lines into a few **patterns** (templates with the variable parts replaced by `<*>`), learn which patterns are normal and how often, and alert on a pattern that is **new** or **suddenly much more frequent**.

## Analogy: a mail room
| Log patterns | Mail room |
|---|---|
| A log line | A letter |
| A pattern / template | The kind of letter: "invoice from <*>", "parcel for <*>" |
| Drain | The clerk who sorts by the shape of the envelope, ignoring the names |
| Training window | Last month's mail: what kinds usually arrive, and how many a day |
| NEW pattern | A kind of letter never seen before ("final demand") |
| SPIKE | 300 invoices today instead of the usual 10 |

## How it works (pagerless/detectors/logpatterns.py)
- **Structured first**: our services log a constant `msg` with variables in fields, so `app · level · msg` already is the template (`cart · ERROR · redis error`). Loki counts these per minute server-side: no raw lines needed.
- **Drain for the rest**: the `error` field of WARNING/ERROR lines, and programs that log plain text (Redis). Drain keeps a small tree of templates: lines with the same length and similar tokens join a template, and tokens that differ become `<*>`. We mask ids, IPs and numbers first, so `redis:6379` and `redis:6380` don't make two patterns.
- **Rules** per minute vs the training hour: **new** (never seen, ≥ 3 lines in a minute) or **spike** (≥ 10 × the usual rate and ≥ 10 lines).
- **Pitfall we saw**: on access lines Drain merged `-> 200` and `-> 500` into `-> <*>`, hiding errors. Never let a parser erase the part that matters; that's why structured fields come first.

### Why logs and metrics both
Metrics say *that* something changed (latency up, errors up). Logs often say *what*: "Connection refused", "pricing rule not found". A new error pattern is also a strong, explainable signal for the agent ("this line appeared at 16:36 for the first time today").

## Common mistakes
- Treating every new line as an anomaly (ids, timestamps): mask variables first.
- Letting the parser merge lines that differ in a meaningful token (status codes, error types).
- Training on a window that contains the same incident (then it isn't "new").
- Alerting on one line (one retry log isn't a burst).

## Interview questions
1. Why not alert on log lines directly?
2. What does Drain do, in one sentence?
3. Why does logging constant messages with variables in fields help anomaly detection?

<details><summary>Answers</summary>

1. Every line is unique (ids, times, users), so there's nothing to compare. You need to group lines into patterns and compare pattern counts.
2. It groups log lines into templates by walking a small tree (by length and leading tokens) and replacing the tokens that vary between similar lines with `<*>`.
3. The message itself is the template, so no parser can mis-group it, counting is cheap (Loki does it server-side), and only the genuinely free-text parts (error text, third-party logs) need Drain.
</details>
