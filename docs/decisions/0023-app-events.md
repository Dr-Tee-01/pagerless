# 0023 — App events: aiokafka, outbox on the order document, natural ids for idempotency

**Date:** 2026-11-18 · **Status:** Accepted

## Context
Step 5.2 adds checkout to ShopVerse: orders → payment (mock) → notifier over Kafka (Strimzi, ADR-0022), with "no duplicates on retry". It must run on the 16 GB Mac and keep the conventions of the existing services (FastAPI, identical shared modules, logs/metrics/traces).

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Python Kafka client | **aiokafka 0.15.0** (tested against Kafka 4.3.1 first) | confluent-kafka 2.16.2 (librdkafka) | asyncio-native like FastAPI/pymongo async; pure Python wheel. confluent-kafka is faster, but its latest release was a day old and its async story is thinner |
| Shared Kafka code | **`app/events.py`, identical in every Kafka service** (envelope, Producer, Consumer) | A shared package | Same convention as logs/metrics/tracing; no packaging step |
| Delivery | **At-least-once**: manual commit after handling, idempotent consumers | At-most-once; Kafka transactions (exactly-once) | Never lose an order; exactly-once doesn't cover side effects in MongoDB anyway |
| Idempotency | **Natural ids under unique indexes**: Idempotency-Key (orders), `_id = order_id` (payment), `_id = event_id` (notifier); deterministic event ids `<order>.placed` / `<order>.payment` | A dedup table with random event ids; Redis SETNX | The fact's own id makes duplicates recognisable wherever they come from |
| Publishing | **Outbox on the order document** (`published: false`) + 0.8 s fast path + relay loop every 2 s | Publish inline and fail the checkout; separate outbox collection + transaction (Mongo replica set) | Checkout survives Kafka outages; our Mongo is a single node (no multi-document transactions) |
| Failures in handlers | **Transient → reconnect + replay; other → 3 tries → `dead-letters`** | Always retry; always skip | Don't block a partition on a poison event; don't drop events on a database blip |
| Topics | **`KafkaTopic` YAML**, `auto.create.topics.enable: false` (cluster and compose) | Auto-create | A typo can't silently create a topic with the wrong partition count |
| Event schema | **JSON envelope** `{event_id, type, occurred_at, source, data}`, key = order id | Avro/Protobuf + schema registry | Readable while learning; a registry is more to run |
| Notifier order | **Record, then send** (may lose one on a crash, never duplicates) | Send, then record | A duplicate confirmation email is worse than a rare missing one (a product choice) |
| Size | **1 replica each**, 64-192 Mi | 2 like the other services | RAM; consumers scale by adding replicas up to the partition count (3) |
| Gateway | **`POST /api/checkout` needs `Idempotency-Key`; `GET /api/orders/{id}` only the user's own** | Generate the key in the gateway | Only the client knows that two requests are the same attempt |

## Decision
As above.

## Consequences
- ✅ Retries, replays and outages produce no duplicate charges or notifications (proved by a full consumer-group rewind, journal 021).
- ✅ New signals for the agent: consumer lag, dead letters, unpublished orders, orders stuck in `placed`.
- ⚠️ The agent's tools still know only gateway/cart/catalog (vocabulary + leak review needed before Phase 6 adds Kafka faults).
- ⚠️ Timeouts are tight: gateway 3 s ≥ cart read 1.5 s + publish 0.8 s + cart clear 0.5 s.
