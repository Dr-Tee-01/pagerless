# 0022 — Kafka on kind: Strimzi operator, one KRaft node, client tools in their own pod

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Phase 5 needs Kafka on the local kind cluster (16 GB Mac, Docker VM 7.8 GiB, ~4.7 GiB already used) for app events (5.2) and a replayable telemetry pipeline (5.3), and later as something to break.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| How to run Kafka | **Strimzi operator 1.3.1 (Helm), `Kafka` + `KafkaNodePool` + `KafkaTopic` resources** | Bitnami-style Helm chart; hand-written StatefulSet; Kafka in Docker Compose | Kubernetes-native (topics as YAML, operator handles config, certificates, upgrades); same operator pattern as Chaos Mesh / kube-prometheus-stack; the widely used CNCF project |
| Metadata | **KRaft** (Kafka 4.3.1) | ZooKeeper | Kafka 4 has no ZooKeeper mode; one system less, less RAM |
| Size | **1 node with both roles (controller + broker), RF 1, 1 GiB limit, heap 512 MiB, 2 Gi PVC** | 3 brokers + 3 controllers | RAM: measured +1.2 GiB for operator + broker + entity operator. Fault tolerance can't be learned with one node: revisit in Phase 6 if we break Kafka |
| Operator scope | **Watches only ns `kafka`** | All namespaces | Least privilege; the cluster lives there |
| Listener | **Internal plain 9092** (`pagerless-kafka-bootstrap.kafka:9092`) | TLS / external NodePort | Only in-cluster services use it; TLS + KafkaUser auth when real data flows (5.3) |
| Retention | **24 h / 256 MB per partition** (demo topic 1 h) | Defaults (7 days, unbounded size) | Laptop disk |
| CLI tools | **Separate `kafka-client` pod (same image, own 1 GiB limit, 128 MiB heap per tool)** | `kubectl exec` into the broker | 4 console consumers inside the broker pod OOMKilled it (journal 020) |
| Images | **Pulled by the nodes from quay.io** | `kind load` an archive | Worked first time; the image is large and not ours |

## Decision
As above; installed by `scripts/k8s-up.sh` with the platform, before the shop.

## Consequences
- ✅ Topics are YAML in git; `kubectl get kafkatopic` shows them.
- ⚠️ ~1.9 GiB of Docker memory left: watch it when 5.2 adds services.
- ⚠️ Single node, RF 1: a broker restart is a full outage (seen during the OOM; data survived on the PVC).
