# 24 — Telemetry pipelines: fan-out, OTLP, and replaying from Kafka

## In one sentence
A **telemetry pipeline** collects logs, metrics and events in one place and **fans them out** to several destinations: a store you *search* (Loki, Prometheus) and a **stream** you can *read live and rewind* (Kafka), so new consumers (detectors, an archive, a correlator) can be added without touching the services.

## Analogy: CCTV with a recorder
| Telemetry pipeline | CCTV |
|---|---|
| Alloy (the collector) | The cable box every camera is plugged into |
| Loki / Prometheus | The monitor wall in the security room: search and look |
| Kafka telemetry topics | The recorder: keeps the last 2 hours on tape |
| Fan-out | One camera feed going to the monitor AND the recorder |
| Replay from an offset/time | Rewinding the tape to 13:00 and watching again |
| Retention | The tape gets overwritten after 2 hours |
| Dropping chaos events at the source | Blurring the part of the picture that shows the answer key |

## How it works in Pagerless
```
pods' logs ─► Alloy loki.source.kubernetes ─► loki.process ─┬─► Loki                         (search)
                                                             └─► otelcol.receiver.loki ─► batch ─► Kafka telemetry.logs
shop pods :9102 ─► Alloy prometheus.scrape (30 s) ─► keep RED/events/payments/memory ─► OTLP ─► Kafka telemetry.metrics
k8s events (shop) ─► loki.source.kubernetes_events ─► DROP chaos ─┬─► Kafka telemetry.k8s-events
                                                                  └─► keep ScalingReplicaSet ─► Kafka telemetry.deploys
```
- **OTLP** (OpenTelemetry Protocol) is the standard shape for logs, metrics and traces. We write it as JSON (`otlp_json`): a message holds a batch (`resourceLogs` → `scopeLogs` → `logRecords`, or `resourceMetrics` → … → `dataPoints`).
- **Batching** trades latency for efficiency: up to 2 s and 400 log lines per Kafka message. Too big and Kafka refuses the record (the 1 MB default `message.max.bytes`).
- **Replay**: Kafka keeps a **timestamp index** per partition, so it can answer "which offset is the first record at or after 13:00?" (`offsetsForTimes`; on the CLI `kafka-consumer-groups --reset-offsets --to-datetime`). A fresh consumer group starts there and reads forward.

### Two clocks
Every Kafka record has a timestamp: by default the time the **producer wrote it** (CreateTime). The telemetry inside has its own time (when the log line was printed, when the event happened). Replaying "since 13:00" by Kafka time means "what *arrived* since 13:00". When a collector restarts and ships a backlog, old events arrive with new Kafka timestamps: a detector must use the telemetry's own time.

### A live topic never goes quiet
"Read until there's nothing new" never ends on a busy topic. A replay should read up to the **end offsets as they were when it started** (= the replay group's lag at that moment), then stop.

### Why fan-out instead of letting detectors query Loki/Prometheus?
| Query the stores | Read a stream |
|---|---|
| Poll every N seconds, re-reading overlapping windows | Each record once, pushed as it arrives |
| Each detector adds load on Loki/Prometheus | Readers are independent consumer groups; Kafka serves them from disk/page cache |
| "What did the data look like 40 min ago?" = a new query | Rewind the offset and run the same code again (test a detector on yesterday's incident) |
| Simple | Another system to run, disk to budget |

## Common mistakes
- **Sending everything**: all of Prometheus' series every 15 s would swamp a laptop Kafka. Choose the signals (we keep ~20 metric names).
- **Unbounded batches**: bigger than `message.max.bytes` → *permanent* error, data dropped.
- **Using Kafka time as event time** (see the two clocks).
- **Forgetting retention** when you promise a replay window (we keep 2 h to promise "the last hour").
- **Leaking the answer key** through telemetry: Chaos Mesh events are filtered in the collector, before anything downstream can read them.

## Interview questions
1. Why copy telemetry into Kafka when it's already in Loki and Prometheus?
2. How does Kafka find "the records since 13:00"?
3. A replay "since 10 minutes ago" returned events from an hour ago. Why?
4. What happens if a batch is larger than Kafka's max message size, and how do you prevent it?

<details><summary>Answers</summary>

1. Stores are for searching; a stream is for processing. Detectors read each record once as it arrives, independently, without loading Loki/Prometheus, and can rewind to re-run on past data.
2. Each partition has a time index (timestamp → offset). `offsetsForTimes` (or `--reset-offsets --to-datetime`) returns, per partition, the first offset with a timestamp ≥ the requested time; the consumer seeks there.
3. Kafka timestamps are the write time: the collector had restarted and shipped a backlog of older Kubernetes events, which got new Kafka timestamps. The events' own times are older.
4. The producer gets a permanent "record too large" error and (in the OTel exporter) drops the batch. Cap the batch size (`send_batch_max_size`), compress, or raise `message.max.bytes` on purpose.
</details>
