# 22 — Kafka: topics, partitions, offsets, consumer groups, KRaft, Strimzi

## In one sentence
**Kafka** is a durable, ordered, append-only log that many programs can write to and read from at their own pace: producers append **events** to **topics**, a topic is split into **partitions** for parallelism, each consumer tracks its position with an **offset**, and consumers in the same **group** share the partitions between them.

## Analogy: a newspaper archive with numbered pages
| Kafka | Newspaper archive |
|---|---|
| Topic (`orders`) | One newspaper title |
| Partition (0, 1, 2) | Separate binders for that title, so several readers can read at once |
| Event / record | One article, glued in at the end of a binder; never edited |
| Offset | The page number in a binder |
| Producer | A journalist adding articles |
| Consumer | A reader with a bookmark |
| Committed offset | The bookmark left in the binder so you can resume tomorrow |
| Consumer group | A team of readers splitting the binders: each binder is read by exactly one team member |
| Retention | How long the archive keeps old binders (time or size) |
| Broker | The archive building |
| Controller (KRaft) | The archive's head librarian, who keeps the catalogue of binders and who looks after which |
| Strimzi | A building manager you hire to run the archive for you on Kubernetes |

## How it works

### Topics and partitions
- A record is `key, value, timestamp, headers`. Records with the **same key go to the same partition** (hash of the key), so per-key **order is guaranteed**; across partitions there is no global order.
- More partitions = more parallel consumers, but each partition is an ordered unit: pick the key to match what must stay in order (e.g. `order_id`).

### Offsets and consumer groups
- Each partition is a numbered sequence (offset 0, 1, 2…). A consumer reads from an offset and **commits** how far it got.
- All consumers with the same `group.id` share the partitions: 3 partitions + 2 consumers → one reads 2 partitions, the other 1. A third consumer joins → **rebalance** → one partition each. A fourth sits idle (more consumers than partitions is useless).
- Different groups each get **every** record (fan-out): the notifier and the analytics job both read `orders` independently.
- **Lag** = newest offset − committed offset: how far behind a group is. A key SRE signal (Phase 6).

### Delivery guarantees (step 5.2)
- **At-least-once** (the usual default): commit *after* processing; a crash in between means re-processing, so consumers must be **idempotent** (processing twice = processing once).
- At-most-once: commit before processing (can lose records). Exactly-once: transactions + idempotent producers (more complex).

### KRaft: no ZooKeeper
Older Kafka needed a separate ZooKeeper cluster for metadata. **Kafka 4 runs only in KRaft mode**: some Kafka nodes act as **controllers** (metadata via the Raft consensus protocol), others as **brokers** (data); on a laptop one node does both. One fewer system to run.

### Strimzi: an operator
Strimzi installs **custom resources** (`Kafka`, `KafkaNodePool`, `KafkaTopic`, `KafkaUser`) and an **operator** that turns them into StatefulSet-like pods, Services, certificates and config, and handles upgrades: the same pattern as Chaos Mesh (concept 15) and kube-prometheus-stack.

## How Pagerless uses it
- **5.2:** ShopVerse emits business events (`orders` → `payment` → `notifier`), teaching idempotency and at-least-once delivery.
- **5.3:** telemetry (logs, metrics, Kubernetes events, deploys) flows into Kafka topics so detectors can **replay** the last hour, and several consumers (detectors, correlator, archive) read the same stream.
- **Phase 6:** consumer lag and broker health become signals the agent can reason about, and Kafka itself becomes something to break.

## Commands (step 5.1)
Run the tools in the **`kafka-client` pod**, never in the broker pod (they are JVMs and would share the broker's memory limit). `$BOOTSTRAP` is set in that pod.
```bash
kubectl -n kafka get kafka,kafkanodepool,kafkatopic              # the custom resources
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-topics.sh --bootstrap-server $BOOTSTRAP --describe --topic demo'
echo "order-1:hello" | kubectl -n kafka exec -i kafka-client -- sh -c 'bin/kafka-console-producer.sh --bootstrap-server $BOOTSTRAP --topic demo --reader-property parse.key=true --reader-property key.separator=:'
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-console-consumer.sh --bootstrap-server $BOOTSTRAP --topic demo --group g1 --from-beginning --max-messages 12 --formatter-property print.partition=true --formatter-property print.key=true'
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-consumer-groups.sh --bootstrap-server $BOOTSTRAP --describe --group g1'            # offsets and LAG
kubectl -n kafka exec kafka-client -- sh -c 'bin/kafka-consumer-groups.sh --bootstrap-server $BOOTSTRAP --describe --group g1 --members --verbose'   # who owns which partition
```

## Common mistakes
- **Expecting global order** across partitions.
- **More consumers than partitions** (the extras idle).
- **Committing before processing** and losing records, or after without idempotency and double-processing.
- **Changing the partition count** of a keyed topic (keys move to different partitions; per-key order breaks).
- **Replication factor 1 in production** (fine on a laptop, a single point of failure anywhere else).
- **Unbounded retention** filling the disk.
- **A new group starts at the newest offset** (`auto.offset.reset=latest`): events written before its consumers own their partitions are skipped. Use `--from-beginning` (earliest) when you want history.
- **Running client tools inside the broker pod**: each is a JVM sharing the broker's memory limit (4 consumers OOMKilled our broker in 5.1).

## Interview questions
1. Why do records with the same key always land in the same partition, and why does that matter?
2. A topic has 3 partitions. What happens with 1, 2, 3 and 4 consumers in one group?
3. Why does at-least-once delivery require idempotent consumers?
4. What did KRaft replace, and why is that simpler to run?

<details><summary>Answers</summary>

1. The producer hashes the key to choose the partition, and a partition is strictly ordered, so all events for one key (one order) are processed in the order they were written.
2. 1 consumer reads all 3; 2 share them 2+1; 3 get one each; the 4th is idle. Joins and leaves trigger a rebalance.
3. Offsets are committed after processing, so a crash between processing and committing replays the record; processing it twice must have the same effect as once (e.g. dedupe by event id).
4. ZooKeeper, a separate cluster that stored Kafka's metadata. KRaft keeps metadata inside Kafka (controllers using Raft), so there is one system to deploy, secure, monitor and upgrade.
</details>
