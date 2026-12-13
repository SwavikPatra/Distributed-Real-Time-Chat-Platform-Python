from __future__ import annotations

import asyncio
import logging

import pytest

from app.bus import Bus
from app.config import Config


@pytest.fixture
async def bus_factory():
    buses: list[Bus] = []

    async def make() -> Bus:
        bus = Bus(Config.from_env().redis_addr)
        await bus.ping()
        buses.append(bus)
        return bus

    yield make
    for bus in buses:
        await bus.close()


async def test_publish_reaches_other_bus(bus_factory):
    publisher = await bus_factory()
    subscriber = await bus_factory()
    received: asyncio.Queue = asyncio.Queue()
    subscriber.subscribe(lambda group_id, payload: received.put_nowait((group_id, payload)))
    await asyncio.sleep(0.3)

    await publisher.publish("group-a", b"hello")

    assert await asyncio.wait_for(received.get(), timeout=3) == ("group-a", b"hello")


async def test_group_frames_do_not_cross_subscribe(bus_factory):
    publisher = await bus_factory()
    x_bus = await bus_factory()
    y_bus = await bus_factory()
    x_frames: list = []
    y_frames: list = []
    x_bus.subscribe(
        lambda group_id, payload: x_frames.append((group_id, payload)) if group_id == "X" else None
    )
    y_bus.subscribe(
        lambda group_id, payload: y_frames.append((group_id, payload)) if group_id == "Y" else None
    )
    await asyncio.sleep(0.3)

    await publisher.publish("X", b"x-frame")
    await publisher.publish("Y", b"y-frame")
    await asyncio.sleep(0.3)

    assert x_frames == [("X", b"x-frame")]
    assert y_frames == [("Y", b"y-frame")]


async def test_subscriber_reconnects_after_forced_disconnect(bus_factory):
    bus = await bus_factory()
    received: asyncio.Queue = asyncio.Queue()
    bus.subscribe(lambda group_id, payload: received.put_nowait(payload))
    await asyncio.sleep(0.3)

    await bus._pubsub.aclose()
    await asyncio.sleep(4)

    await bus.publish("group-b", b"after-reconnect")
    assert await asyncio.wait_for(received.get(), timeout=3) == b"after-reconnect"


async def test_publish_with_redis_down_logs_but_does_not_raise(caplog):
    bus = Bus("127.0.0.1:6399")
    with caplog.at_level(logging.WARNING):
        await bus.publish("group-z", b"payload")
    assert "publish" in caplog.text
    await bus.close()
