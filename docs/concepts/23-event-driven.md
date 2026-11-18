# 23 — Event-driven design: events, idempotency, the outbox, dead letters

## In one sentence
Instead of one service **calling** the next and waiting, it **announces a fact** ("order 42 was placed") on Kafka; whoever cares reacts in their own time. Because Kafka delivers **at least once**, every reaction must be **idempotent** (doing it twice = doing it once).

## Analogy: a restaurant kitchen with order tickets
| Event-driven | Kitchen |
|---|---|
| `orders` service | The waiter who takes your order |
| `order.placed` event on Kafka | The ticket pinned on the rail |
| `payment`, `notifier` consumers | The cook and the cashier, each reading the rail at their own pace |
| Idempotency-Key | The table number + order number on the ticket: a second identical ticket is recognised and ignored |
| Outbox | The waiter's notepad: the order is written down first, and the ticket goes on the rail when there's a moment, even if the rail was full when you ordered |
| At-least-once delivery | Tickets sometimes get read twice (the cook drops one and picks it up again) |
| Dead-letter topic | The "can't read this ticket" tray for the manager |

## How it works in ShopVerse
```
POST /api/checkout (Idempotency-Key) → orders ─ MongoDB: order {published: false}
                                          └─ Kafka "orders": order.placed (key = order_id)
payment  (group payment)  ← orders    → charge once (_id = order_id) → Kafka "payments": payment.succeeded/failed
notifier (group notifier) ← payments  → one notification per event (_id = event_id)
orders   (group orders)   ← payments  → order status placed → paid / payment_failed
```

### Commands and events
- A **command** asks for something and can be refused ("place this order" → 409 cart empty). It goes to exactly one handler and the caller waits.
- An **event** states a fact in the past tense ("order.placed"). It can't be refused; any number of consumers react independently. Adding a new reaction (a loyalty-points service) needs no change to `orders`.

### Idempotency at every step
| Where a duplicate can come from | Guard |
|---|---|
| The client retries a checkout (lost response) | `Idempotency-Key` header, **unique index** on it: the retry returns the same order (200, `Idempotent-Replayed: true`) |
| Two retries race | The unique index makes one insert fail with a duplicate key: return the winner's order |
| `order.placed` published twice (fast path + relay, or a replay) | Deterministic `event_id` = `<order_id>.placed`; payment's record `_id` = order_id: a second charge is impossible |
| payment crashed after charging, before publishing | On the duplicate it **re-publishes the stored result** (same `event_id`) |
| `payment.*` delivered twice | notifier's record `_id` = event_id: the duplicate is recognised and nothing is sent |
| `payment.*` arrives after the status changed | orders only updates an order whose status is still `placed` |

The pattern: **pick a natural id for the fact, store it under a unique index, and treat "duplicate key" as "already done".**

### The transactional outbox (simplified)
Writing to MongoDB and to Kafka are two separate systems: there's no single transaction across both. If we published first and then the database write failed, the shop would announce an order that doesn't exist; if we wrote the order and then crashed before publishing, nobody would ever charge it.
So: **write the order with `published: false`** (this is the outbox), try to publish at once (0.8 s budget), and let a **relay loop** publish anything still unpublished. Checkout keeps working while Kafka is down; the events go out when it's back. (The textbook version keeps a separate outbox collection, written in the same database transaction as the order.)

### At-least-once in the consumer
- Commit the offset **after** handling: a crash in between replays the event (never loses it).
- A replay covers the whole uncommitted batch, so events *before* the failing one can come again too.
- **Transient** errors (database or Kafka unreachable): stop, reconnect with backoff, replay. **Permanent** errors (bad data, a bug): retry 3 times, then put the event on `dead-letters` with the error and move on, so one bad event doesn't block its partition.

### Traces across Kafka
The producer puts the W3C `traceparent` into the record headers and the consumer continues it, so one trace shows HTTP → orders → Kafka → payment → Kafka → notifier (as for HTTP calls in step 2.3).

## How Pagerless uses it
- New failure modes for the agent: consumer **lag** (a consumer down or slow), events in **dead-letters**, orders stuck in `placed` (payment down), unpublished orders piling up (Kafka down).
- 5.3 sends telemetry through Kafka the same way; Phase 6 detects lag anomalies.

## Common mistakes
- **"Exactly once" thinking**: assuming each event is processed once. Design for twice.
- **Random event ids for facts that can be re-published**: then a duplicate looks like a new event.
- **Publishing before the database write** (announcing something that may not exist) or without an outbox (losing events when Kafka is down).
- **Infinite retries on a poison event**: the partition stops moving. Dead-letter it.
- **Dead-lettering transient errors**: a database blip shouldn't throw away good events.
- **Side effects before recording** (sending the email, then crashing before noting it) when duplicates are unacceptable; or the reverse when losing one is unacceptable: pick consciously.

## Interview questions
1. Why does at-least-once delivery force idempotent consumers, and how did you make the payment step idempotent?
2. What problem does the outbox pattern solve?
3. A client times out on checkout and retries. How do you avoid charging twice?
4. When should an event go to a dead-letter topic, and when should the consumer just retry?

<details><summary>Answers</summary>

1. The offset is committed after processing, so a crash replays events. Payment stores its record with `_id = order_id`: a replayed order hits a duplicate key and is not charged again (the stored result is re-published).
2. You can't write to the database and to Kafka atomically. Saving the order with `published: false` first, then publishing (immediately or via a relay), guarantees every saved order is eventually announced and nothing is announced that wasn't saved, and it keeps checkout working while Kafka is down.
3. The client sends an `Idempotency-Key` and reuses it on retry; orders keeps a unique index on it and returns the existing order. Downstream, payment is keyed by order id, so even a duplicated event can't charge twice.
4. Dead-letter when the event itself can never succeed (unparseable, violates the schema, triggers a bug), after a few retries. Retry (reconnect, replay) when the problem is the environment: database or Kafka unreachable.
</details>
