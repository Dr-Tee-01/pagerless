# 021 — App events: checkout → payment → notification, with no duplicates

**Date:** 2026-11-18 · **Roadmap step:** 5.2 · **Branch:** `step/5.2-app-events` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
▶ Phase 5: Kafka
   ✅ 5.1 Kafka on kind via Strimzi
   ✅ 5.2 shop events: order → payment → notification, no duplicates on retry   ← this entry
      5.3 telemetry → Kafka, replay the last hour
```
**Analogy:** a restaurant. The waiter (orders) writes your order on a notepad first, then pins a ticket on the rail (Kafka). The cook (payment) and the cashier (notifier) read the rail at their own pace. Tickets sometimes get read twice, so every ticket has a number, and a number that's already been done is ignored.

## 🎯 Goal
ShopVerse gets checkout: `orders`, `payment` (mock) and `notifier` services talking through Kafka. Done when: order → event → notification, with no duplicates on retry.

## 🧠 Concepts learned
- **Commands vs events, idempotency keys, the outbox, at-least-once consumers, dead letters, traces across Kafka** → [concepts/23-event-driven.md](../concepts/23-event-driven.md)

## 🛠 What we built
| File | What it is |
|---|---|
| `services/{orders,payment,notifier}/app/events.py` (identical) | Envelope `{event_id, type, occurred_at, source, data}`; `Producer` (lazy start, acks=all, idempotent producer, time limit, traceparent in headers); `Consumer` (commit after handling, reconnect + replay on transient errors, 3 tries → `dead-letters`, lag gauge) |
| `services/orders/` | `POST /orders` (Idempotency-Key required, unique index; 201 new / 200 replayed / 409 empty cart / 503 cart or Mongo down), `GET /orders/{id}`, `/status`; outbox (`published: false` + 0.8 s fast path + relay every 2 s); consumes `payments` → status `paid` / `payment_failed` |
| `services/payment/` | Mock: `_id = order_id` (one charge per order), deterministic rules (over $100,000 or 1 in 20 declined), re-publishes the stored result on a duplicate |
| `services/notifier/` | `_id = event_id` (one notification per event), record-then-send; `GET /notifications?order_id=` |
| `services/gateway/` (0.8) | `POST /api/checkout` (needs `Idempotency-Key`), `GET /api/orders/{id}` (only your own: someone else's is a 404) |
| `services/loadgen/` (0.2) | Shoppers check out (and 1 in 10 retries with the same key); a few give up |
| `compose.yaml` | `kafka` (apache/kafka 4.3.1, `localhost:9094` for tests, auto-create off), `kafka-init` job (topics), the three services, gateway → orders |
| `k8s/shop/{orders,payment,notifier}.yaml`, `config.yaml` | Deployments (1 replica, own db via `MONGO_DB`), `ORDERS_URL`, `KAFKA_BOOTSTRAP` |
| `k8s/kafka/topics.yaml`, `kafka-cluster.yaml` | Topics `orders` (3), `payments` (3), `dead-letters` (1, 7 days); `auto.create.topics.enable: false` |
| `k8s/observability/podmonitor.yaml` | Scrape the three new services |
| `scripts/k8s-up.sh` | Doesn't load the compose-only Kafka image into kind; loadgen 0.2 |
| Shared `logs.py` / `metrics.py` / `tracing.py` | Comment now says "every Python service" (still identical ×6). Comment-only, so catalog 0.10 / cart 0.8 were not re-versioned: the running images behave identically |
| ADR-0023, concept 23 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/5.2-app-events` (after merging 5.1) | Branch | |
| 2 | PyPI JSON for `aiokafka`, `confluent-kafka`; Docker Hub tags for `apache/kafka` | Which client, which image? | aiokafka 0.15.0 (3 weeks old); confluent-kafka 2.16.2 released **that day** (too fresh); apache/kafka has 4.3.1 (= the cluster) |
| 3 | Add `kafka` to `compose.yaml`; `docker compose up -d kafka` | Local Kafka for tests | healthy in 6 s, 287 MiB |
| 4 | `uv run --no-project --with aiokafka==0.15.0 python -I check.py` (scratchpad) | **Does aiokafka work with Kafka 4.3.1?** | ✅ produced 5 (idempotent, acks=all), consumed 5 in a group, committed. One `GroupCoordinatorNotAvailableError` while Kafka created `__consumer_offsets`, then fine |
| 5 | Read cart's model and the gateway's proxy | What does a cart look like? | `items[{product_id,name,price_cents,quantity,line_total_cents}]`, `total_cents` |
| 6 | Create 3 service folders; copy `logs/metrics/tracing.py`; update their comment in all 6 services; `md5 -q` | Shared modules | 1 distinct copy per file across 6 services |
| 7 | Write `events.py`, `orders/` (db, cart client, main), `payment/`, `notifier/`; `uv lock && uv sync` ×3 | The services | 55 / 51 / 51 packages locked, aiokafka 0.15.0; all import |
| 8 | orders tests (`uv run pytest -q`) | Checkout, idempotency, outbox, status updates | **9 passed** first run |
| 9 | Add `tests/test_events.py` | Consumer loop: replay after a transient error, poison → dead letters | 11 passed. Note: after the failure, the event *before* it in the batch was handled again too (at-least-once) |
| 10 | payment + notifier tests | Duplicate order → 1 charge (result published twice, same event id); triple event → 1 notification | 3 passed, 2 passed |
| 11 | Time budget review → `publish(timeout=)`, fast path 0.8 s, cart read 1.5 s / clear 0.5 s | Kafka down mustn't make checkout exceed the gateway's 3 s | 11 passed |
| 12 | Gateway: `orders` upstream, `/api/checkout`, `/api/orders/{id}`, 3 tests | | 30 passed |
| 13 | compose: `kafka-init`, `orders`, `payment`, `notifier`, gateway `ORDERS_URL` 0.8; k8s-up.sh skips `apache/kafka`; `docker compose config` | | valid |
| 14 | `docker compose up -d --build` | Whole shop locally | all healthy; kafka-init "Created topic orders / payments / dead-letters" |
| 15 | `e2e.sh` (scratchpad) ×2 against `localhost:8006` | **End to end locally** | add 201 → checkout 201 → same key again **200 `idempotent-replayed: true`, same order** → cart emptied → status `payment_failed` (card declined, 1 in 20) with 1 notification; 2nd run: `paid`, "Your order is confirmed" |
| 16 | `docker compose logs … \| grep` | Does the trace cross Kafka? | `orders | order placed | trace 1dd9fce4ee03` and `payment | payment processed | trace 1dd9fce4ee03`: **same trace** |
| 17 | k8s manifests, topics, PodMonitor, `auto.create.topics.enable: false`; `kubectl apply -k … --dry-run=server` | | all valid |
| 18 | `docker compose stop catalog cart gateway orders payment notifier kafka` | RAM before the rollout | 5.26 GiB of 7.8 |
| 19 | `./scripts/k8s-up.sh` (background); meanwhile loadgen checkout + 0.1 → 0.2 **edited into k8s-up.sh while it ran** | | ❌ exit 1: loadgen `ImagePullBackOff` (0.2 not built: the running script had already built 0.1). Shop fine: orders, payment, notifier, gateway Running |
| 20 | `./scripts/k8s-up.sh` again | | exit 0; loadgen 0.2 loaded and running |
| 21 | `e2e.sh http://localhost:8007`; `kubectl -n kafka get kafkatopic`; lag per group | **End to end on the cluster** | ✅ 201 → 200 replayed, same order, `paid`; 4 topics Ready; lag 0 |
| 22 | Wait (bounded loop) for 20 orders from the shoppers; loadgen summary | Real traffic | 22 orders after ~250 s; 28 shoppers, 12.9 rps, **0 failures** |
| 23 | `replay.sh`: scale payment + notifier to 0, `kafka-consumer-groups.sh --reset-offsets --to-earliest --execute` for both groups, scale up, wait for lag 0, count in Mongo | **💥 The done-when test: replay every event** | Offsets of all 6 partitions reset to 0; replayed in ~8 s. Counts before 23/23/23, after 30/30/30 (shoppers kept buying) |
| 24 | Prometheus: `payments_total`, `notifications_total`, `events_consumed_total`, `events_consumer_lag` | What happened during the replay | **payment: 23 duplicates recognised, 0 charged twice**; **notifier: 46 duplicates** (its own replay + payment re-publishing); lag 0 everywhere |
| 25 | Mongo aggregate over payments; orders/payments/notifications counts; max notifications per order | Invariants | **42 = 42 = 42, max 1 notification per order, 0 stuck in `placed`, 0 unpublished.** But 21 "amount over limit" |
| 26 | Mongo: product prices, units per order | Why so many over the limit? | Products average **$5,042** (max $24,993); orders hold ~6 units (max 27) |
| 27 | Payment limit $5,000 → $100,000 (payment 0.2); test; `k8s-up.sh`; annotate change-cause for orders/notifier 0.1, payment 0.2, gateway 0.8 | | 3 passed; exit 0 |
| 28 | All test suites (runner, pagerless, 6 services; orders with local Kafka started and stopped again) | Nothing else broke | 26 · 41 + 1 skipped · 28 · 28 · 30 · 11 · 3 · 2 |
| 29 | `./scripts/check-secrets.sh`; commit; merge into `main` | | exit 0 |

## 👀 What we observed, and what it means
- **The replay is the real proof.** Rewinding a consumer group to the beginning is the worst case of at-least-once: every event is delivered again. Nothing was charged or notified twice, because each step records the fact's own id under a unique index.
- **Duplicates come from more places than you think.** The notifier saw each payment event *three* times: the original, payment re-publishing it (on purpose, in case it had crashed before publishing), and its own rewind.
- **The outbox keeps checkout alive**: with Kafka down, the order is still taken (test) and goes out later; the customer never sees Kafka.
- **One trace crosses Kafka** (traceparent in the record headers), so the agent can follow an order from the gateway to the notification.
- **Thresholds need real data**: a $5,000 limit declined half the orders because the seeded catalog is expensive.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| `GroupCoordinatorNotAvailableError` (once) | First consumer group on a fresh Kafka: `__consumer_offsets` didn't exist yet | Nothing: the client retries |
| Checkout could exceed the gateway's 3 s with Kafka down | Producer connect + send had 10 s timeouts | Fast-path publish 0.8 s, cart 1.5 s / 0.5 s; the relay uses 10 s |
| loadgen `ImagePullBackOff`, k8s-up.sh timed out | Edited k8s-up.sh while it ran | Re-run; never edit a running script |
| Half the payments "amount over limit" | Limit picked without looking at prices | $100,000; payment 0.2 |
| orders tests: 11 errors | Local Kafka stopped (RAM) | Start it for the tests |

## 🤔 Decisions made
- [ADR-0023](../decisions/0023-app-events.md): aiokafka; identical `events.py`; at-least-once + idempotent consumers via natural ids; outbox on the order; dead letters for permanent errors only; topics as YAML with auto-create off; record-then-send in the notifier; 1 replica each.

## ✅ Check your understanding
1. During the replay, why did the notifier see 46 duplicates for 23 orders?
2. Why does payment publish the result again when it sees an order it already charged?
3. Kafka is down for 5 minutes. What does a shopper see at checkout, and what happens to their order?

<details><summary>Answers</summary>

1. Each old payment event arrived twice more: once because payment, replaying `orders`, re-published every stored result (same event id), and once because the notifier's own group was rewound over `payments`. Both were recognised by `_id = event_id`.
2. A previous attempt might have charged and then crashed before publishing; the offset wasn't committed, so the order comes back. Re-publishing the stored result (same event id) makes sure the result is announced, and downstream ignores it if it was already seen.
3. A normal 201 with their order (the outbox saves it with `published: false`; the 0.8 s publish attempt fails quietly). The relay publishes it when Kafka is back, then payment and notification follow; the order shows `placed` until then.
</details>

## 💼 Interview talking points
- "Checkout is event-driven over Kafka with at-least-once delivery. I proved idempotency by rewinding the consumer groups to offset 0: every event was reprocessed and nothing was charged or notified twice."
- "Idempotency uses the fact's natural id under a unique index (Idempotency-Key, order id, event id), with deterministic event ids so duplicates are recognisable."
- "An outbox keeps checkout working while Kafka is down; poison events go to a dead-letter topic instead of blocking a partition; trace context rides in Kafka headers."

## ❓ Open questions / revisit later
- The agent's tools and prompt know only gateway/cart/catalog: add orders/payment/notifier and Kafka signals (lag, dead letters), with a leak review (concept 19), before Phase 6.
- Kafka broker metrics (Strimzi metrics config) for lag from the broker's side.
- A real transactional outbox needs a Mongo replica set (multi-document transactions).
- Scale payment to 3 replicas and watch the group split partitions under load.

## ⏭ Next step
5.3 — Telemetry pipeline: logs / metrics / Kubernetes events / deploys → Kafka topics; replay the last hour.
