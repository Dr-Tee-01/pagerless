# 020 — Kafka fundamentals: a log that many programs share

**Date:** 2026-11-18 · **Roadmap step:** 5.1 · **Branch:** `step/5.1-kafka-fundamentals` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phase 4: the agent explains what broke (🎯 M3)
▶ Phase 5: Kafka
   5.1 Kafka on kind via Strimzi; produce/consume from the CLI   ← this entry
   5.2 shop events: order → payment → notification, no duplicates
   5.3 telemetry → Kafka, replay the last hour
```
**Analogy:** until now the services phone each other: if nobody picks up, the message is lost. Kafka is a shared notebook. Writers add lines at the end, and each reader keeps a bookmark and reads at their own pace, even an hour later. A team of readers can split the notebook's chapters (partitions) so that nobody reads the same line twice.

## 🎯 Goal
Kafka running on the kind cluster via the Strimzi operator; produce and consume from the command line. Done when: two consumers in one group split the partitions.

## 🧠 Concepts learned
- **Topics, partitions, keys, offsets, consumer groups, lag, rebalancing, KRaft, operators** → [concepts/22-kafka.md](../concepts/22-kafka.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `k8s/kafka/strimzi-values.yaml` | Operator settings: watch only ns `kafka`, 256 Mi request / 384 Mi limit |
| `k8s/kafka/kafka-cluster.yaml` | `KafkaNodePool dual` (1 node, controller + broker, 2 Gi PVC, 1 Gi limit, heap 512 Mi) + `Kafka pagerless` (4.3.1, internal listener 9092, replication factor 1, retention 24 h / 256 MB) |
| `k8s/kafka/topic-demo.yaml` | `KafkaTopic demo`: 3 partitions, 1 h retention |
| `k8s/kafka/client.yaml` | `kafka-client` pod for the CLI tools (same image, own memory limit, `$BOOTSTRAP` set) |
| `k8s/kafka/namespace.yaml`, `kustomization.yaml` | `kubectl apply -k k8s/kafka` |
| `scripts/k8s-up.sh` | Installs Strimzi + applies `k8s/kafka` + waits for Ready, with the platform |
| ADR-0022, concept 22 | Why Strimzi / one KRaft node / client pod |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `docker stats --no-stream` (summed); `docker info` | Room for Kafka? | 4.68 GiB used of the Docker VM's 7.8 GiB |
| 2 | `git switch -c step/5.1-kafka-fundamentals`; `helm search repo strimzi/strimzi-kafka-operator --versions` | Branch; chart available | 1.3.1 (latest) |
| 3 | `kubectl get storageclass` | Which disk type for the PVC? | `standard (default)` = local-path |
| 4 | `kubectl create namespace kafka …`; `helm upgrade --install strimzi strimzi/strimzi-kafka-operator --version 1.3.1 -n kafka -f strimzi-values.yaml --wait` | Install the operator | `strimzi-cluster-operator` Running after 60 s; **10 new CRDs** (`kubectl get crd \| grep strimzi`) |
| 5 | `kubectl apply -k k8s/kafka --dry-run=server`, then for real | Ask the operator for a Kafka | `kafka/pagerless`, `kafkanodepool/dual`, `kafkatopic/demo` created |
| 6 | `kubectl -n kafka wait kafka/pagerless --for=condition=Ready --timeout=300s`; `get pods -o wide` | Wait until it's up | Ready in ~2.5 min: `pagerless-dual-0` (the Kafka node), `pagerless-entity-operator` (2 containers: topics + users), the operator |
| 7 | `kubectl -n kafka get kafka pagerless -o jsonpath=…` | Version and address | `4.3.1`, metadata `4.3-IV0`, `pagerless-kafka-bootstrap.kafka.svc:9092` |
| 8 | `kafka-topics.sh --describe --topic demo` | The topic as Kafka sees it | 3 partitions, leader = node 0 for all, `retention.ms=3600000` (from the YAML) |
| 9 | 12 lines `order-K:order-K step i` → `kafka-console-producer.sh --property parse.key=true --property key.separator=:`; `kafka-get-offsets.sh` | Produce keyed events | `demo:0:6 demo:1:3 demo:2:3`. Warning: `--property is deprecated … Use --reader-property` |
| 10 | `kafka-console-consumer.sh --group g1 --from-beginning --max-messages 12 --formatter-property print.partition=true …` | Read everything back | Same key → same partition, in order: order-1 → p1, order-4 → p2, order-2 and order-3 → p0; steps 1, 2, 3 in order within each |
| 11 | `kafka-consumer-groups.sh --describe --group g1` | Bookmarks | CURRENT-OFFSET = LOG-END-OFFSET on all 3 partitions, **LAG 0**; "no active members" (the consumer exited) |
| 12 | `two-consumers.sh` (2 consumers in group g2 in the background, wait until both joined, produce 12, compare) | **The done-when test**, try 1 | Both joined with **0 partitions** and got **0 events**: the group's partitions are shared out a few seconds after joining, and a new group starts at the newest offset, so the events were skipped |
| 13 | Same, but wait until the members own all 3 partitions (`--members`: 2 members / 3 partitions) before producing | Try 2 | ✅ **Consumer A owns `demo:2` (3 events), consumer B owns `demo:0,1` (9 events)**: the group split the partitions, no event read twice |
| 14 | `four-consumers.sh` (4 consumers in group g4, inside the broker pod, `--timeout-ms 30000`) | 💥 More consumers than partitions | Hung: the wait loop never saw "4/3"; stopped with TaskStop |
| 15 | `kubectl -n kafka get pod pagerless-dual-0 -o jsonpath=…lastState`; `cat /sys/fs/cgroup/memory.peak` | Why? | **Broker OOMKilled (exit 137)** at 11:29:50: 4 consumer JVMs ran *inside the broker container* and shared its 1 GiB limit |
| 16 | `kafka-get-offsets.sh` after the restart | Data lost? | No: `demo:0:18 demo:1:9 demo:2:9` (36 events), kept on the PVC |
| 17 | Write `client.yaml`; add to the kustomization; `kubectl apply -k k8s/kafka`; `kafka-topics.sh --bootstrap-server $BOOTSTRAP --list` from the client | Tools in their own pod | `__consumer_offsets` (where groups' bookmarks live) and `demo` |
| 18 | `four-consumers.sh` from `kafka-client`, bounded wait | 💥 Retry | 4 members: three own one partition each, **the fourth owns 0 (idle)**; client pod peak 672 MiB; broker restarts still 1 |
| 19 | `scripts/k8s-up.sh` += Strimzi + `kubectl apply -k k8s/kafka` + wait; `bash -n`; run it | Kafka comes back on a rebuild | exit 0; second run: Helm upgrade in place, Kafka objects `unchanged` |
| 20 | `docker stats` again; `memory.current` of broker and client | Cost | **5.89 GiB of 7.8** (+1.2 GiB); broker 538 MiB |
| 21 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

Before 5.1 (same day): the logging fix was rolled out and verified (journal 015 addendum).

## 👀 What we observed, and what it means
- **The key decides the partition**, so all events for one order stay in order. There is no order *across* partitions (order-1 and order-4 lines interleave freely).
- **A consumer group shares partitions, one owner each.** 2 consumers → 2 + 1, 4 consumers → 1 + 1 + 1 + idle. The partition count is the ceiling on parallel consumers: choose it with that in mind.
- **Bookmarks (committed offsets) live in Kafka** (`__consumer_offsets`), so a consumer that restarts picks up where its group left off; LAG tells you how far behind it is.
- **A new group starts at the end by default**: history is only read with `--from-beginning` (earliest). Easy to "lose" events this way when testing.
- **Operators turn intent into machinery**: we wrote three short YAML objects and got a configured Kafka, a Service, a topic and a topic manager.
- **Memory is the constraint on this laptop.** Kafka cost 1.2 GiB; the broker died the moment something else shared its limit.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| 2 consumers joined but owned 0 partitions and got 0 events | Partitions are assigned shortly after joining; the new group started at the newest offset, after the 12 events | Wait until the group's members own all 3 partitions, then produce |
| 4-consumer demo hung | Consumers quit after 30 s idle (`--timeout-ms`) before the group settled; the wait loop had no limit | Bounded wait (30 checks), longer timeout |
| Kafka broker OOMKilled (exit 137) | 4 consumer JVMs ran inside the broker container, sharing its 1 GiB limit | `kafka-client` pod with its own limit and a 128 MiB heap per tool; never run tools in the broker |
| `--property is deprecated` | Kafka 4.3 renamed the producer's option | `--reader-property` |

## 🤔 Decisions made
- [ADR-0022](../decisions/0022-kafka-strimzi.md): Strimzi operator, one KRaft node with both roles, replication factor 1, internal listener, short retention, CLI tools in their own pod.

## ✅ Check your understanding
1. A topic has 3 partitions and your group has 4 consumers. What does the 4th do, and how would you make it useful?
2. Why did order-2's three events come back in order, while order-1 and order-2 events were not in a global order?
3. You start a brand-new consumer group and see nothing, although the topic has 36 events. Why?

<details><summary>Answers</summary>

1. Nothing: it is idle (0 partitions) and only takes over if another member leaves. To use it, increase the partition count (careful with keyed topics: keys move to different partitions).
2. All events with the same key are hashed to the same partition, and a partition is strictly ordered. Different partitions are independent, so there is no order across them.
3. A new group starts at the newest offset by default (`auto.offset.reset=latest`); use `--from-beginning` (earliest) to read history.
</details>

## 💼 Interview talking points
- "I run Kafka 4 (KRaft, no ZooKeeper) on Kubernetes with the Strimzi operator: clusters and topics are YAML in git."
- "I demonstrated consumer groups splitting partitions and the idle extra consumer, and why the partition count caps parallelism."
- "I OOMKilled my own broker by running CLI tools inside its container, which taught me that pods share one memory limit, so tools get their own pod."

## ❓ Open questions / revisit later
- The newer consumer rebalance protocol (KIP-848, `group.protocol=consumer`): the CLI recommends it; try it in 5.2.
- Kafka metrics in Prometheus (Strimzi's metrics config + PodMonitor) for consumer lag in Phase 6.
- TLS + `KafkaUser` authentication when real telemetry flows (5.3).

## ⏭ Next step
5.2 — App events: `orders`, `payment` (mock) and `notifier` services; order → event → notification, no duplicates on retry.
