# 025 — Log patterns: "a new kind of error line just appeared"

**Date:** 2026-11-18 · **Roadmap step:** 6.3 · **Branch:** `step/6.3-log-patterns` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
▶ Phase 6: ML detection → 🎯 M4
   ✅ 6.1 baselines · ✅ 6.2 Isolation Forest
   ✅ 6.3 log patterns: new or suddenly frequent log patterns   ← this entry
      6.4 correlator: 50 alerts → 1 incident
```
**Analogy:** a mail room that knows which kinds of letter usually arrive and how many. It doesn't read every letter; it notices "final demand" letters, never seen before, arriving by the dozen.

## 🎯 Goal
A "new or suddenly frequent log pattern" detector. Done when: it detects a `Connection refused` burst.

## 🧠 Concepts learned
- **Log templates, Drain, masking, structured logging as templates, new vs spike rules** → [concepts/27-log-patterns.md](../concepts/27-log-patterns.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `pagerless/src/pagerless/detectors/logpatterns.py` | Pattern = `app · level · msg` for structured lines (counted by Loki server-side); Drain3 for the `error` field of WARNING/ERROR lines and for Redis' plain text, with ids/IPs/numbers masked; rules: new ≥ 3/min, spike ≥ 10× and ≥ 10/min vs the previous hour |
| `detectors/loki.py` | Loki through Grafana's proxy: metric queries and paged raw lines |
| `detectors/__main__.py` | `logs --test A/B [--train-minutes 60] [--out]` (alert windows for `runner detect-eval`) |
| `pagerless/tests/test_logpatterns.py` | Drain wildcards; new needs ≥ 3 lines; spike needs ≥ 10×; window merging |
| `pagerless/pyproject.toml` | `drain3==0.9.11` (pinned: unmaintained since 2022) |
| ADR-0027, concept 27 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | PyPI JSON for drain3 | Is it alive? | 0.9.11, **last release 2022-07** |
| 2 | `uv run --no-project --python 3.12 --with drain3==0.9.11 python -I t.py` (6 sample lines) | Does it work on 3.12? | ✅ `redis:6379`/`redis:6380` → `connecting to <*> Connection refused.`; but **`-> 200` and `-> 500` merged into `-> <*>`** |
| 3 | Read cart's Redis error handler | What will the burst look like? | `log.error("redis error", extra={"error": "ConnectionError: …"})` |
| 4 | `uv add drain3==0.9.11`; write `loki.py`, `logpatterns.py`, `logs` command | | |
| 5 | `logs --test <last 15 min> --train-minutes 60` | Normal logs | **0 findings** (the 16:07 latency fault writes no new patterns: that's the metrics' job). Training hour had 422 patterns (battery/wake chaos) |
| 6 | `tests/test_logpatterns.py`; `uv run pytest -q` | | 55 passed, 1 skipped |
| 7 | 💥 `kubectl -n shop scale statefulset/redis --replicas=0` (16:35:36), back to 1 at 16:36:51 | Redis down | cart ready again 16:37:01 |
| 8 | `logs --test 16:33/16:40` | Detected? | ✅ 1 alert window 16:35-16:37: `cart · ERROR · redis error` **new ×150**, gateway rate limiter fail-open ×738, 503s up to checkout. But the error text was **`Name or service not known`**, not "Connection refused" |
| 9 | 💥 `kubectl -n shop exec redis-0 -- kill 1` (16:38:00; a second kill at 16:38:31 didn't register) | Redis **process** dies, the pod (and its address) stays | restart count 1; ready again by 16:38:31 |
| 10 | `logs --test 16:37/16:41` | **The done-when test** | ✅ **`cart · ERROR · redis error \| ConnectionError: Error <NUM> connecting to redis:<NUM>. Connection refused.` new ×9 at 16:38**, plus the DNS variant ×101 and `redis error` as a *spike* (×110 vs 3.8/min: the 16:35 outage was now in the training hour) |
| 11 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

## 👀 What we observed, and what it means
- **Logs say *what***: metrics would show 503s; the patterns say "Redis: name not known" or "Redis: connection refused", which are two different failures.
- **"Connection refused" ≠ "name not known"**: deleting the Redis pod removed its DNS name (a headless StatefulSet Service lists pods, not a stable IP), so clients couldn't even resolve it. Killing only the process kept the address and nothing listened: refused. A restart shows both within seconds.
- **The training hour decides what's "new"**: after the 16:35 outage, `redis error` was known, and only the spike rule fired on it. Rolling training windows forget incidents slowly.
- **Structured logging pays off**: our own messages are templates already; Drain is only needed for free text. Fed everything, Drain merged 200 with 500.
- **Ripple effects are visible**: one Redis outage produced ~25 new patterns across cart, gateway and orders, which is exactly what a correlator must fold into one incident (6.4).

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Drain merged `-> 200` with `-> 500` | One differing token makes a wildcard | Structured `msg` as the pattern; Drain only for free text |
| Redis outage gave "Name or service not known", not "Connection refused" | Scaling a StatefulSet to 0 removes the pod's DNS record | Kill the process instead (`kill 1`): same address, nothing listening |
| Second `kill 1` didn't register | Issued right as the container came back | One restart was enough for the burst |

## 🤔 Decisions made
- [ADR-0027](../decisions/0027-log-patterns.md): structured msg first, Drain3 (pinned) for error text and plain-text logs, Loki as the source, simple new/spike rules.

## ✅ Check your understanding
1. Why did the detector call `redis error` "new" at 16:36 but a "spike" at 16:38?
2. Why did stopping the Redis pod produce "Name or service not known" instead of "Connection refused"?
3. Why not feed every log line to Drain?

<details><summary>Answers</summary>

1. At 16:36 the training hour (15:33-16:33) had never seen it. By 16:38 the training hour (15:37-16:37) contained the 16:35 outage, so the pattern was known (3.8/min on average) and only a 10× jump could flag it.
2. Redis' Service is headless for the StatefulSet: its DNS name resolves to the pods themselves. With no pod there is no record, so the lookup fails before any connection is attempted.
3. Drain turns differing tokens into `<*>`, and it can't know that a status code or error type matters. Our services already log constant messages, so those are exact templates; Drain is only needed for free text.
</details>

## 💼 Interview talking points
- "I detect new and spiking log patterns: structured messages are templates already, and Drain mines only the free-text error parts."
- "The detector told two Redis failures apart that metrics can't: DNS resolution failing versus connection refused."
- "One Redis outage created ~25 new patterns across three services, which is why detection feeds a correlator."

## ❓ Open questions / revisit later
- Persist Drain's templates (drain3 can save state) so patterns keep stable ids across runs.
- A cooldown so an incident in the training hour doesn't mute the next one ("known" too soon).
- Read `telemetry.logs` from Kafka when the detector runs in-cluster.

## ⏭ Next step
6.4 — Correlator: group anomalies from all detectors into incidents with ranked suspects (50 alerts → 1 incident).
