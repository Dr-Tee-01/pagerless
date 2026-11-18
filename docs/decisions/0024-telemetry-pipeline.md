# 0024 — Telemetry pipeline: Alloy fans out to Kafka (OTLP JSON), chaos filtered at the source

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 5.3: logs, metrics, Kubernetes events and deploys must also flow into Kafka, so detectors (Phase 6) can read a live stream and replay the last hour. Loki/Prometheus stay the search stores. Laptop budget: ~1.6 GiB Docker memory left, Kafka on one node with a 2 Gi disk.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Collector | **The Alloy we already run** (`otelcol.exporter.kafka` ×4) | A separate OpenTelemetry Collector; Prometheus remote_write → a bridge | No new pod (RAM); Alloy already has the logs; same config language |
| Logs path | **Fan-out from the existing `loki.process`**: Loki and Kafka get the same lines | A second log reader | Read the pods once |
| Metrics path | **Alloy scrapes the shop pods itself every 30 s, keeps ~20 metric names** | Prometheus remote_write everything | Kafka would get thousands of platform series; we pick the signals |
| K8s events | **`loki.source.kubernetes_events` (shop), Chaos Mesh events dropped in the collector** | Ship all, filter in consumers | The answer key must never reach anything downstream (concept 19) |
| Deploys | **The `ScalingReplicaSet` events, routed to `telemetry.deploys`** | A deploy-watcher service with images and change-cause | No new code/pod; the agent's `get_deploy_history` has the details |
| Encoding | **OTLP JSON**, batched (2 s, ≤ 400 log lines per record) | OTLP protobuf; raw lines | Readable while learning; standard shape. Batches > 1 MB were dropped, hence the cap |
| Topics | **4 `KafkaTopic`s, 2 h retention, ≤ 256 MB/partition; logs 3 partitions** | 1 topic for everything | Separate readers and retention per signal; the 2 h keep the "last hour" promise |
| Replay | **CLI: throwaway group, `--reset-offsets --to-datetime`, read exactly the lag, delete the group** (`scripts/telemetry-replay.sh`) | A Python service | Shows the mechanism; detectors (Phase 6) use `offsetsForTimes` in code |

## Decision
As above.

## Consequences
- ✅ Every signal detectors need is in Kafka, replayable for 2 h; Loki and Prometheus untouched.
- ✅ Chaos Mesh events dropped at the source (Alloy counts them: `loki_process_dropped_lines_total{reason="chaos_mesh_event"}`).
- ⚠️ Metric types are lost on the way (gauges; histograms as `_bucket/_count/_sum` series). Values are complete; revisit before Phase 6 relies on histogram math.
- ⚠️ Kafka timestamps are arrival times: a collector restart re-ships old events with new timestamps; consumers must use the telemetry's own time.
- ⚠️ Alloy peaked at its 384 Mi limit (mostly page cache) → 512 Mi.
- ⚠️ k8s-up.sh installs Alloy before Kafka: on a fresh cluster the exporters retry until Kafka is up.
