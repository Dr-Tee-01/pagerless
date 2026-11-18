"""The shared consumer loop (app/events.py, identical in every Kafka service): at-least-once delivery,
replay after a transient failure, dead letters for events that can never be processed."""

import asyncio
import json
import os
import uuid

from aiokafka import AIOKafkaProducer
from pymongo.errors import AutoReconnect

from app import events
from tests.conftest import _read_all

TOPIC = os.environ["TOPIC_PAYMENTS"]       # a test topic made by conftest; nothing else consumes it here


async def produce(*values: bytes) -> None:
    p = AIOKafkaProducer(bootstrap_servers=events.bootstrap())
    await p.start()
    try:
        for v in values:
            await p.send_and_wait(TOPIC, v, key=b"k")
    finally:
        await p.stop()


async def run_until(consumer: events.Consumer, done, timeout: float = 20) -> None:
    task = asyncio.create_task(consumer.run())
    try:
        for _ in range(int(timeout * 10)):
            if done():
                return
            await asyncio.sleep(0.1)
        raise AssertionError("consumer did not finish in time")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def event(n: int) -> bytes:
    return json.dumps(events.new_event("test", {"n": n}, source="test", event_id=f"e{n}")).encode()


def test_a_transient_failure_replays_from_the_last_commit():
    async def scenario():
        await produce(event(1), event(2))
        seen, failed = [], []

        async def handler(e):
            if e["event_id"] == "e2" and not failed:
                failed.append(1)
                raise AutoReconnect("mongo went away")             # transient: not the event's fault
            seen.append(e["event_id"])

        group = f"g-{uuid.uuid4().hex}"
        await run_until(events.Consumer(TOPIC, group, handler, events.Producer()), lambda: "e2" in seen)
        return seen

    seen = asyncio.run(scenario())
    assert seen.count("e2") == 1 and "e1" in seen                  # e2 retried after reconnecting, not lost


def test_an_event_that_always_fails_goes_to_the_dead_letter_topic():
    async def scenario():
        await produce(b"not json", event(3))
        seen = []

        async def handler(e):
            if e["event_id"] == "e3":
                seen.append("e3")

        producer = events.Producer()
        group = f"g-{uuid.uuid4().hex}"
        try:
            await run_until(events.Consumer(TOPIC, group, handler, producer), lambda: "e3" in seen)
        finally:
            await producer.stop()
        return await _read_all(os.environ["TOPIC_DEAD_LETTERS"])

    letters = asyncio.run(scenario())
    bad = [e for _, e, _ in letters if e["data"]["event"] == "not json"]
    assert bad and bad[0]["type"] == "dead_letter" and "JSONDecodeError" in bad[0]["data"]["error"]
