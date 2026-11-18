# Kafka, orders and payments

## The flow
orders saves an order (published=false) and publishes order.placed to topic orders; payment consumes it, charges once (by order id) and publishes payment.succeeded/failed to payments; notifier and orders consume payments. Kafka runs in namespace kafka (Strimzi, one node).

## Symptoms
Orders stuck in "placed": payment is down or lagging (consumer group lag on orders). Unpublished orders growing (/status unpublished_orders): Kafka unreachable from orders; checkout still works (outbox). Events in topic dead-letters: a consumer hit an event it can never process; read the error in the dead letter.

## Lag
Lag = log-end offset − committed offset per partition. Growing lag with a running consumer = too slow; lag with no members = the consumer is down.
