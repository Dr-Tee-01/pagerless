"""Kafka events (step 5.2): one envelope, a producer, and an at-least-once consumer loop.

The same file is copied into every service that uses Kafka (keep them identical).

Envelope (the JSON value of every Kafka record):
  {"event_id": "<order_id>.placed", "type": "order.placed", "occurred_at": "...", "source": "orders",
   "data": {...}}
The record KEY is the entity id (the order id), so all events of one order land in the same partition
and are read in the order they were written.

Delivery is AT-LEAST-ONCE: the consumer commits its offset only AFTER the handler has finished, so a
crash in between replays the event. Handlers must therefore be IDEMPOTENT (processing an event twice
has the same effect as once), usually by recording the event/entity id under a unique index.

Two kinds of failure in a handler:
  transient (database or Kafka unreachable)  → stop, reconnect with backoff, replay from the last commit
  anything else (a bug, an event we can't understand) → retry a few times, then send it to the
      dead-letter topic and move on, so one bad event can't block its partition forever
Trace context travels in the record headers (`traceparent`), so one trace covers
HTTP → orders → Kafka → payment → Kafka → notifier.
"""

import asyncio
import contextlib
import json
import logging
import os
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.errors import KafkaError
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode
from prometheus_client import Counter, Gauge
from pymongo.errors import PyMongoError

log = logging.getLogger("events")
tracer = trace.get_tracer("events")

DEAD_LETTERS = os.getenv("TOPIC_DEAD_LETTERS", "dead-letters")
MAX_ATTEMPTS = 3
TRANSIENT = (KafkaError, PyMongoError, OSError, asyncio.TimeoutError)

PUBLISHED = Counter("events_published_total", "Events written to Kafka", ["topic", "type", "outcome"])
CONSUMED = Counter("events_consumed_total", "Events read from Kafka, by what happened to them",
                   ["topic", "group", "outcome"])  # processed / dead_letter
LAG = Gauge("events_consumer_lag", "Events in a partition this consumer group has not processed yet",
            ["topic", "partition", "group"])

Handler = Callable[[dict], Awaitable[None]]


def bootstrap() -> str:
    return os.getenv("KAFKA_BOOTSTRAP", "localhost:9094")


def new_event(type_: str, data: dict, *, source: str, event_id: str | None = None) -> dict:
    """event_id should be DETERMINISTIC when the same fact may be published twice (e.g. "<order>.placed"),
    so consumers can recognise the duplicate."""
    return {"event_id": event_id or uuid.uuid4().hex, "type": type_,
            "occurred_at": datetime.now(timezone.utc).isoformat(), "source": source, "data": data}


class Producer:
    """Started lazily: Kafka being down must never stop a service from starting (it retries later)."""

    def __init__(self) -> None:
        self._producer: AIOKafkaProducer | None = None
        self._lock = asyncio.Lock()

    async def _ensure(self) -> AIOKafkaProducer:
        async with self._lock:
            if self._producer is None:
                p = AIOKafkaProducer(bootstrap_servers=bootstrap(), acks="all", enable_idempotence=True,
                                     request_timeout_ms=5000)
                try:
                    await p.start()
                except BaseException:
                    with contextlib.suppress(Exception):
                        await p.stop()
                    raise
                self._producer = p
            return self._producer

    async def publish(self, topic: str, key: str, event: dict, timeout: float = 10.0) -> None:
        """Write one event and wait until Kafka has stored it (acks=all), at most `timeout` s
        (connecting included). Raises on failure or timeout."""
        with tracer.start_as_current_span(f"{topic} publish", kind=SpanKind.PRODUCER, attributes={
                "messaging.system": "kafka", "messaging.destination.name": topic,
                "messaging.kafka.message.key": key, "messaging.message.id": event["event_id"]}) as span:
            carrier: dict[str, str] = {}
            propagate.inject(carrier)                       # traceparent of THIS span
            try:
                await asyncio.wait_for(self._send(topic, key, event, carrier), timeout=timeout)
            except Exception as exc:
                PUBLISHED.labels(topic, event["type"], "error").inc()
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                raise
            PUBLISHED.labels(topic, event["type"], "ok").inc()

    async def _send(self, topic: str, key: str, event: dict, carrier: dict[str, str]) -> None:
        producer = await self._ensure()
        await producer.send_and_wait(topic, json.dumps(event).encode(), key=key.encode(),
                                     headers=[(k, v.encode()) for k, v in carrier.items()])

    async def stop(self) -> None:
        if self._producer is not None:
            with contextlib.suppress(Exception):
                await self._producer.stop()
            self._producer = None


class Consumer:
    """Reads `topic` as consumer group `group` and awaits handler(event) for every event, forever.
    Run it as a background task: `asyncio.create_task(consumer.run())`."""

    def __init__(self, topic: str, group: str, handler: Handler, producer: Producer) -> None:
        self.topic, self.group, self.handler, self.producer = topic, group, handler, producer
        self.connected = False

    async def run(self) -> None:
        backoff = 1.0
        while True:
            consumer = AIOKafkaConsumer(
                self.topic, bootstrap_servers=bootstrap(), group_id=self.group,
                enable_auto_commit=False,          # we commit ourselves, AFTER processing
                auto_offset_reset="earliest",      # a new group starts at the oldest event: none are skipped
            )
            try:
                await consumer.start()
                self.connected, backoff = True, 1.0
                log.info("consumer started", extra={"topic": self.topic, "group": self.group})
                await self._loop(consumer)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # transient: reconnect and replay from the last committed offset
                log.warning("consumer stopped, will reconnect", extra={
                    "topic": self.topic, "group": self.group, "error": f"{type(exc).__name__}: {exc}",
                    "retry_in_s": backoff})
            finally:
                self.connected = False
                with contextlib.suppress(Exception):
                    await consumer.stop()
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    async def _loop(self, consumer: AIOKafkaConsumer) -> None:
        while True:
            batch = await consumer.getmany(timeout_ms=1000, max_records=50)
            for tp, records in batch.items():
                for record in records:
                    await self._handle(record)
                await consumer.commit({tp: records[-1].offset + 1})   # "next to read" = last done + 1
            for tp in consumer.assignment():
                end = consumer.highwater(tp)
                if end is not None:
                    LAG.labels(tp.topic, str(tp.partition), self.group).set(max(end - await consumer.position(tp), 0))

    async def _handle(self, record) -> None:
        context = propagate.extract({k: v.decode() for k, v in (record.headers or [])})
        with tracer.start_as_current_span(f"{record.topic} process", context=context, kind=SpanKind.CONSUMER,
                                          attributes={"messaging.system": "kafka",
                                                      "messaging.destination.name": record.topic,
                                                      "messaging.consumer.group.name": self.group,
                                                      "messaging.kafka.offset": record.offset}) as span:
            try:
                event = json.loads(record.value)
                span.set_attribute("messaging.message.id", event.get("event_id", ""))
            except ValueError as exc:
                await self._dead_letter(record, None, exc)
                return
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    await self.handler(event)
                    CONSUMED.labels(record.topic, self.group, "processed").inc()
                    return
                except TRANSIENT:
                    raise                                    # not the event's fault: reconnect, replay
                except Exception as exc:
                    log.warning("event handler failed", extra={
                        "topic": record.topic, "group": self.group, "event_id": event.get("event_id"),
                        "attempt": attempt, "error": f"{type(exc).__name__}: {exc}"})
                    if attempt == MAX_ATTEMPTS:
                        span.record_exception(exc)
                        span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                        await self._dead_letter(record, event, exc)
                        return
                    await asyncio.sleep(0.2 * attempt)

    async def _dead_letter(self, record, event: dict | None, exc: Exception) -> None:
        letter = new_event("dead_letter", {
            "topic": record.topic, "partition": record.partition, "offset": record.offset,
            "group": self.group, "error": f"{type(exc).__name__}: {exc}",
            "event": event if event is not None else record.value.decode(errors="replace")}, source=self.group)
        await self.producer.publish(DEAD_LETTERS, (record.key or b"").decode(errors="replace"), letter)
        CONSUMED.labels(record.topic, self.group, "dead_letter").inc()
        log.error("event sent to the dead-letter topic", extra={
            "topic": record.topic, "group": self.group, "offset": record.offset,
            "event_id": (event or {}).get("event_id"), "error": f"{type(exc).__name__}: {exc}"})
