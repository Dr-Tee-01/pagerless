# 022 — Telemetry pipeline: logs, metrics, events and deploys into Kafka, replayable

**Date:** 2026-11-18 · **Roadmap step:** 5.3 · **Branch:** `step/5.3-telemetry-pipeline` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
▶ Phase 5: Kafka
   ✅ 5.1 Kafka on kind via Strimzi
   ✅ 5.2 shop events, no duplicates
   ✅ 5.3 telemetry → Kafka, replay the last hour   ← this entry  (Phase 5 done)
Phase 6: ML detection → 🎯 M4 (next)
```
**Analogy:** CCTV. Until now the cameras (pods) fed only the monitor wall (Loki, Prometheus), which is good for searching. Now the same feed also goes to a recorder (Kafka) that keeps 2 hours of tape, so the detectors of Phase 6 can watch live *and* rewind.

## 🎯 Goal
Logs, metrics, Kubernetes events and deploys flow into Kafka topics. Done when: we can replay the last hour of telemetry from Kafka.

## 🧠 Concepts learned
- **Fan-out, OTLP, batching limits, replay by time (Kafka's time index), the two clocks, filtering secrets at the source** → [concepts/24-telemetry-pipeline.md](../concepts/24-telemetry-pipeline.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `k8s/observability/alloy-values.yaml` | Alloy (already collecting logs) also exports to Kafka: logs fan-out (batches ≤ 400 lines), its own 30 s scrape of the shop's metrics (~20 names), Kubernetes events in `shop` with **Chaos Mesh events dropped**, deploys = `ScalingReplicaSet` events; memory limit 512 Mi |
| `k8s/kafka/telemetry-topics.yaml` | `telemetry.logs` (3 partitions), `telemetry.metrics`, `telemetry.k8s-events`, `telemetry.deploys`; 2 h, ≤ 256 MB per partition |
| `scripts/telemetry-replay.sh` | Replay the last N minutes of a topic: throwaway group → `--reset-offsets --to-datetime` → read exactly the lag → delete the group |
| `scripts/telemetry_summary.py` | Summarise OTLP JSON (records per minute, per app/level, per metric, per event reason); stdlib only |
| ADR-0024, concept 24 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `docker stats` (summed); `helm -n observability get values alloy`; Alloy pod image + `memory.current` | Starting point | 5.74 GiB of 7.8; Alloy **v1.22.0**, one Deployment, 87 MiB of 256 MiB |
| 2 | `docker run --rm grafana/alloy:v1.22.0 --help` | Can Alloy check a config offline? | yes: `alloy validate` |
| 3 | Extend `alloy-values.yaml`; `helm template … --show-only templates/configmap.yaml` → `config.alloy`; `docker run … validate` | Write + check the pipeline before deploying | `validate: ok` (first try to extract the config with system `python3 -c "import yaml"`: `ModuleNotFoundError`, so it goes through `uv run --with pyyaml`) |
| 4 | `kubectl apply -k k8s/kafka`; `helm upgrade --install alloy … --wait` | Topics + new Alloy | 4 topics Ready; Alloy revision 12 |
| 5 | `kafka-get-offsets.sh` ×4; Alloy logs filtered on `level=error` | Data arriving? | logs 43, metrics 12, k8s-events 450, deploys 56 records; **but `kafka record exceeds max message size` (2.0-2.2 MB), "Dropping data"**, all at 12:09:07 |
| 6 | Batch cap `send_batch_size 200`, `send_batch_max_size 400`; validate; upgrade; wait for the ConfigMap to reach the pod and the config-reloader to fire | Fix the oversized batches | reloaded 12:10:29; no errors after that |
| 7 | Consume `telemetry.k8s-events` + a few `telemetry.logs` messages; summarise in Python | What's in there? | 450 events (Pod 292, ReplicaSet 82, Deployment 56, Job 20), **0 mention chaos**; a log record keeps app/pod/level as attributes and the JSON line as body; 61 lines per Kafka message |
| 8 | 💥 `runner run pod-kill-catalog --jitter 0 --cooldown 0`; count Chaos Mesh events in `shop` | Prove the chaos filter with real chaos | killed 12:11:25, recovered in 76 s, 0 gateway 5xx; **11 Chaos Mesh events** in `shop` |
| 9 | Consume `telemetry.k8s-events` again; Alloy `/metrics` via `kubectl get --raw …/pods/<alloy>:12345/proxy/metrics` | Did they leak? | 458 events, **0 about chaos**, the killed pod's own events present (`Killing`, `Unhealthy`, `Scheduled`, `Started`…); `loki_process_dropped_lines_total{reason="chaos_mesh_event"} 11` |
| 10 | Write `telemetry-replay.sh` + `telemetry_summary.py`; replay 3 min of logs | First replay | Offsets found by time (25/31/29); summary crashed: `TypeError … 'type' and 'type'` (Mac python 3.9) → `from __future__ import annotations` |
| 11 | Replay again | | **Hung**: `--timeout-ms` never fires on a live topic; stopped with TaskStop, 2 leftover groups deleted; script now reads exactly the group's lag |
| 12 | Replay 3 min of `telemetry.logs` | | ✅ 91 messages, **1,779 log lines**: gateway 607, catalog 500, mongo 403, cart 190, loadgen 46, orders 17, payment 8, notifier 8 |
| 13 | Replay `telemetry.metrics` (5 min) and `telemetry.deploys` (10 min) | | metrics ✅ ~1,354 points/min; **every metric an OTLP gauge**, histograms as `_bucket/_count/_sum`. deploys: returned events from 11:10-12:03 although asked for 10 min: Kafka time = **arrival** time (Alloy shipped the backlog at 12:09) |
| 14 | `du -sh` per telemetry partition | Disk | after ~10 min: logs 17.8 MB, metrics 4.5 MB, events 0.4 MB → ~270 MB over 2 h |
| 15 | Try `honor_metadata = true`; then filter after the OTLP conversion (`otelcol.processor.filter`) | Get real metric types | Both still gauges (and the second lost the buckets for ~3 min, 12:21-12:24) → restored the working config, gap recorded |
| 16 | Alloy `memory.current` / `memory.peak` / `memory.stat`; restarts | Cost | 180 MiB now, **peak = the 384 Mi limit** (anon 81, file cache 72), 0 restarts → limit 512 Mi; total 6.00 GiB of 7.8 |
| 17 | Alloy restarted (resources change); errors + `otelcol_exporter_sent_log_records_total` | Does the batch cap survive a start-up burst? | **56,061 lines sent, 0 failed**; one `loki.write` 400 (Loki refusing re-shipped old lines) |
| 18 | 13:11 UTC: `./scripts/telemetry-replay.sh <topic> 60` for logs, metrics, k8s-events; summarise | **💥 The done-when test: replay the last hour** | metrics ✅ **488 messages, 78,240 points, all 61 minutes, 1,354 per minute**; events ✅ 97; logs: 2,082 messages, 146,767 lines, but "05:57 → 20:46 UTC"? |
| 19 | Look at the odd log records | | **Yesterday's** lines (redis "17 Nov 2026 15:01"), arrived 12:25 when Alloy restarted: it re-reads every pod's whole log from the API. The summary printed times without dates |
| 20 | `telemetry_summary.py`: dates + `--since-minutes 61` (filter on the lines' OWN time) | Separate the two clocks | ✅ **112,363 log lines covering all 61 minutes** (gateway 46,048, catalog 37,510, cart 14,186, mongo 10,361, loadgen 2,129, orders 1,040, payment 497, notifier 497); 34,404 older re-shipped lines left out |
| 21 | Hash `(pod, time, line)` over the in-window records | Duplicates? | **22,467 of 115,232 (19%)** are copies re-shipped by the 12:25 restart: the stream is at-least-once too |
| 22 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

## 👀 What we observed, and what it means
- **One collector, two destinations.** The same log line goes to Loki (search) and Kafka (stream). Nothing in the shop changed.
- **The answer key stays out, provably.** During a real pod kill Chaos Mesh wrote 11 events into `shop`; Alloy dropped exactly 11, and the topic has the pod's own events (a detector sees the crash, not who caused it).
- **Batches have a hard ceiling.** Kafka refuses records over 1 MB, and the exporter treats that as permanent: data is dropped, not retried. Cap the batch.
- **Replay is "seek by time, then read forward"**, using Kafka's timestamp index. On a live topic, stop at the end offsets you saw when you started.
- **Two clocks**: Kafka's timestamp is when the record *arrived*; the telemetry carries when it *happened*. A collector restart shows the difference.
- **The last hour replays**: 61 minutes of metrics and 112k log lines, from Kafka alone.
- **A collector restart re-ships history.** Alloy (a Deployment without persistent storage) forgets how far it had read, so on restart it sends every pod's whole log again: old lines (34k, from yesterday) and **duplicates inside the window (19%)**. Telemetry is at-least-once too: detectors must filter by the lines' own time and deduplicate, exactly like the 5.2 consumers.
- **Metric types got lost** between Alloy's scraper and the OTLP converter: the numbers are right, the "this is a histogram" tag isn't. Fine for now; to fix before Phase 6 does histogram maths on the stream.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Log batches of ~2 MB dropped | Start-up burst; Kafka's 1 MB record limit | `send_batch_max_size = 400` |
| Replay never ended | Waiting for silence on a live topic | Read exactly the lag |
| `TypeError` in the summariser | Mac python 3.9 | `from __future__ import annotations` |
| `ModuleNotFoundError: yaml` | System python has no PyYAML | `uv run --no-project --with pyyaml` |
| Metrics all gauges | Type metadata lost in Alloy | Open (2 attempts didn't fix it) |
| Alloy peak at its limit | Start-up burst + page cache | 512 Mi |
| "Future" log times in the replay | Summary printed HH:MM without the date; they were yesterday's re-shipped lines | Dates + `--since-minutes` |

## 🤔 Decisions made
- [ADR-0024](../decisions/0024-telemetry-pipeline.md): reuse Alloy; logs fan-out; own scrape with a short metric list; events with chaos dropped at the source; deploys from `ScalingReplicaSet`; OTLP JSON; 4 topics with 2 h retention; CLI replay.

## ✅ Check your understanding
1. Why filter Chaos Mesh events in Alloy instead of in the detectors that read the topic?
2. A replay "since 10 minutes ago" gives you events from an hour ago. What happened?
3. Why can't the replay script just read until no new messages arrive?

<details><summary>Answers</summary>

1. Once it's in the topic, anything that can read the topic (detectors, the agent later) can see it. The answer key must never reach the stream at all; filtering at the source is the only place where that is guaranteed.
2. Kafka's timestamps are arrival times. Alloy restarted and shipped a backlog of older Kubernetes events, which arrived (and got timestamps) at restart time; their real time is inside the record.
3. The topic is live: new batches arrive every 2 s, so "no new messages" never happens. The script reads the number of records that existed when it started (the replay group's lag) and stops.
</details>

## 💼 Interview talking points
- "I fan out telemetry from one collector to search stores and to Kafka, so detectors get a replayable stream without polling Loki or Prometheus."
- "Replays seek by time through Kafka's timestamp index; I learned the hard way that Kafka time is arrival time, and that a live topic is never 'done'."
- "The fault-injection events that would give away the answer are dropped in the collector, and I proved it with a real pod kill: 11 events injected, 11 dropped, the pod's own events kept."

## ❓ Open questions / revisit later
- **Alloy should remember its read positions across restarts** (a small PVC for its storage path), or detectors must dedupe by `(pod, time, line)`: 19% duplicates after one restart.
- Real metric types in the stream (histograms) before Phase 6.
- Kafka record keys for telemetry (e.g. by app) so one service's data stays in one partition.
- Compression (`zstd`) on the exporters to cut disk and network.
- A deploy record with image and change-cause (today only `ScalingReplicaSet` events).

## ⏭ Next step
Phase 6.1 — Baselines and anomaly detection on the telemetry stream.
