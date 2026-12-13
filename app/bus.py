from __future__ import annotations

import asyncio
import inspect
import logging
import time

import redis.asyncio as redis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)

TRANSIENT_ERRORS = (RedisError, TimeoutError, OSError)

CHANNEL_PREFIX = "group:"
PRESENCE_PREFIX = "presence:"
RETRY_DELAY = 3
PRESENCE_TTL = 150
OP_TIMEOUT = 3


class Bus:
    def __init__(self, addr: str) -> None:
        self.addr = addr
        self.client = redis.Redis.from_url(f"redis://{addr}")
        self._handler = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._pubsub = None

    async def ping(self) -> None:
        async with asyncio.timeout(OP_TIMEOUT):
            await self.client.ping()

    async def publish(self, group_id: str, payload: bytes) -> None:
        try:
            async with asyncio.timeout(OP_TIMEOUT):
                await self.client.publish(f"{CHANNEL_PREFIX}{group_id}", payload)
        except TRANSIENT_ERRORS as exc:
            log.warning("[bus] publish to %s%s failed: %s", CHANNEL_PREFIX, group_id, exc)

    def subscribe(self, handler) -> None:
        self._handler = handler
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self._subscribe_once()
            except asyncio.CancelledError:
                raise
            except TRANSIENT_ERRORS as exc:
                log.warning("[bus] subscription ended: %s, retrying in %ss", exc, RETRY_DELAY)
            if self._stop.is_set():
                break
            try:
                async with asyncio.timeout(RETRY_DELAY):
                    await self._stop.wait()
            except TimeoutError:
                pass

    async def _subscribe_once(self) -> None:
        pubsub = self.client.pubsub()
        self._pubsub = pubsub
        try:
            await pubsub.psubscribe(f"{CHANNEL_PREFIX}*")
            async for message in pubsub.listen():
                if message["type"] != "pmessage":
                    continue
                channel = message["channel"]
                if isinstance(channel, bytes):
                    channel = channel.decode()
                group_id = channel.removeprefix(CHANNEL_PREFIX)
                if self._handler is not None:
                    result = self._handler(group_id, message["data"])
                    if inspect.isawaitable(result):
                        await result
        finally:
            self._pubsub = None
            await pubsub.aclose()

    async def add_presence(self, group_id: str, user_id: str, conn_id: str) -> None:
        try:
            async with asyncio.timeout(OP_TIMEOUT):
                await self.client.zadd(
                    f"{PRESENCE_PREFIX}{group_id}",
                    {f"{user_id}:{conn_id}": int(time.time())},
                )
        except TRANSIENT_ERRORS as exc:
            log.warning("[bus] presence add for %s failed: %s", group_id, exc)

    async def remove_presence(self, group_id: str, user_id: str, conn_id: str) -> None:
        try:
            async with asyncio.timeout(OP_TIMEOUT):
                await self.client.zrem(f"{PRESENCE_PREFIX}{group_id}", f"{user_id}:{conn_id}")
        except TRANSIENT_ERRORS as exc:
            log.warning("[bus] presence remove for %s failed: %s", group_id, exc)

    async def online_users(self, group_id: str) -> list[str]:
        key = f"{PRESENCE_PREFIX}{group_id}"
        cutoff = int(time.time()) - PRESENCE_TTL
        try:
            async with asyncio.timeout(OP_TIMEOUT):
                await self.client.zremrangebyscore(key, "-inf", cutoff)
                members = await self.client.zrangebyscore(key, cutoff, "+inf")
        except TRANSIENT_ERRORS as exc:
            log.warning("[bus] presence query for %s failed: %s", group_id, exc)
            return []
        users = set()
        for member in members:
            if isinstance(member, bytes):
                member = member.decode()
            users.add(member.split(":", 1)[0])
        return sorted(users)

    async def close(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await self.client.aclose()
