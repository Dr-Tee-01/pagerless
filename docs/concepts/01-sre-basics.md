# 01 — SRE basics: incidents, SLOs, MTTD/MTTR, postmortems

## In one sentence
**Site Reliability Engineering (SRE)** is the job of keeping software running reliably, treating operations as an engineering problem: measure it, automate it, learn from every failure.

## Analogy
Think of a hospital emergency room:
- **Monitoring** = the heart-rate monitors on every patient.
- **An alert** = a monitor beeping.
- **An incident** = a patient actually in trouble (many monitors may beep for one patient — that's *alert noise*).
- **The on-call engineer** = the doctor on night shift.
- **Diagnosis (root cause analysis)** = figuring out *why* the patient is crashing, not just treating symptoms.
- **Remediation** = the treatment.
- **The postmortem** = the case review afterwards so the hospital handles it better next time.

**Pagerless is trying to be the night-shift doctor** — for the common, repeatable cases.

## How it works — the vocabulary

| Term | Meaning | Example |
|---|---|---|
| **SLI** (Service Level Indicator) | A number that measures health | % of checkout requests that succeed; p95 latency |
| **SLO** (Service Level Objective) | The target for that number | 99.9% of checkouts succeed over 30 days |
| **Error budget** | How much failure the SLO allows | 0.1% of 30 days ≈ **43 minutes** of failure per month |
| **Alert** | An automatic signal that something crossed a line | "Error rate > 5% for 2 min" |
| **Incident** | A real problem affecting users (one incident can trigger many alerts) | "Checkout is failing" |
| **On-call** | The engineer responsible for responding right now | Gets **paged** (phone alarm) at 3 AM |
| **Root cause** | The underlying reason, not the symptom | Symptom: checkout fails. Root cause: payment v2.3.1 leaks memory |
| **Remediation** | The action that restores service | Roll back to v2.3.0 |
| **Postmortem** | Written review: timeline, cause, impact, follow-ups — **blameless** (about systems, not people) | "Add a memory-regression test to CI" |

### The incident timeline and the metrics we'll measure

```
 fault      detected        diagnosed       fixed        verified
 happens ──────►│──────────────►│─────────────►│────────────►│
         MTTD                                  
         ◄─────►
                         MTTR (fault → service healthy again)
 ◄─────────────────────────────────────────────────────────────►
```

- **MTTD — Mean Time To Detect:** average time from "something broke" to "we know something broke".
- **MTTR — Mean Time To Resolve (or Recover):** average time from "something broke" to "users are fine again".
- These are the two numbers every SRE team is judged on — and the headline numbers of **SRE-Bench** (Phase 9).

### The four golden signals (Google SRE book)
For any service, watch: **Latency** (how slow), **Traffic** (how much), **Errors** (how many fail), **Saturation** (how full — CPU, memory, disk, queue length). Most incidents show up in at least one of these.

## How Pagerless uses it
| SRE step | Pagerless component | Phase |
|---|---|---|
| Monitoring | Prometheus, Loki, Tempo, OpenTelemetry | 2 |
| Detection | ML anomaly detectors | 6 |
| Alert grouping | Correlator (50 alerts → 1 incident) | 6 |
| Diagnosis | AI SRE agent | 4, 7 |
| Remediation | Remediator with guardrails | 8 |
| Postmortem | Postmortem writer | 8 |
| Measuring all of it | SRE-Bench (MTTD, MTTR, accuracy) | 9 |

## Common mistakes
- **Treating symptoms as the root cause.** "Checkout is down" is a symptom. Pagerless must find *why*.
- **Alerting on everything.** Too many alerts → people ignore them (*alert fatigue*). Alert on user-facing symptoms (SLOs), investigate with everything else.
- **Blame-based postmortems.** "Bob deployed a bug" teaches nothing. "Our CI had no memory test" fixes the system.
- **Auto-fixing without verifying.** A "fix" that makes things worse is the worst outcome. Pagerless always verifies and can auto-revert.

## Interview questions
1. What's the difference between an SLI, an SLO and an SLA?
2. Your SLO is 99.9% monthly availability. How much downtime is that?
3. Why is alerting on CPU > 80% often a bad idea?
4. What's the difference between MTTD and MTTR, and which can automation improve?
5. What makes a postmortem "blameless", and why does it matter?

<details><summary>Answers</summary>

1. **SLI** = the measurement (e.g. success rate). **SLO** = the internal target (99.9%). **SLA** = a contract with customers, usually looser than the SLO, with penalties (refunds) if broken.
2. 30 days × 24 h × 60 min × 0.001 ≈ **43.2 minutes** per month.
3. High CPU isn't necessarily a user problem — a service can be at 90% CPU and perfectly fast. Alert on **symptoms users feel** (errors, latency); use CPU for *diagnosis*.
4. MTTD = time to notice; MTTR = time until recovered (includes MTTD). Automation improves **both**: ML detection shrinks MTTD, auto-diagnosis + remediation shrinks the rest of MTTR.
5. It focuses on **what in the system allowed the failure**, not who made the mistake. People share information honestly when they aren't afraid of blame, so the organisation actually learns.
</details>

## Go deeper (optional)
- Google's free *Site Reliability Engineering* book — chapters "Service Level Objectives", "Monitoring Distributed Systems", "Postmortem Culture" (sre.google/books)
