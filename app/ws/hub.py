from __future__ import annotations

import asyncio
import json
import logging

log = logging.getLogger(__name__)

SEND_BUFFER = 64
BROADCAST_QUEUE_DEPTH = 256
PRESENCE_PUBLISH_INTERVAL = 1


class Hub:
    def __init__(self, bus, server_id: str = "") -> None:
        self.bus = bus
        self.server_id = server_id
        self.rooms: dict[str, set] = {}
        self.queue: asyncio.Queue = asyncio.Queue()
        self.dirty: set[str] = set()
        self.last_sent: dict[str, list[str]] = {}
        self.task = asyncio.create_task(self._run())
        self.presence_task = asyncio.create_task(self._flush_presence())

    async def _run(self) -> None:
        while True:
            op, group_id, value, future = await self.queue.get()
            if op == "register":
                self.rooms.setdefault(group_id, set()).add(value)
                result: object = True
            elif op == "unregister":
                room = self.rooms.get(group_id)
                if room is not None:
                    room.discard(value)
                    if not room:
                        del self.rooms[group_id]
                result = True
            elif op == "broadcast":
                evicted = []
                for client in tuple(self.rooms.get(group_id, ())):
                    try:
                        client.send.put_nowait(value)
                    except asyncio.QueueFull:
                        evicted.append(client)
                for client in evicted:
                    room = self.rooms.get(group_id)
                    if room is not None:
                        room.discard(client)
                    asyncio.create_task(client.force_close())
                result = len(evicted)
            elif op == "snapshot":
                result = set(self.rooms.get(group_id, ()))
            elif op == "room_count":
                result = len(self.rooms)
            elif op == "connection_count":
                result = sum(len(room) for room in self.rooms.values())
            else:
                result = None
            if not future.done():
                future.set_result(result)

    async def _command(self, op: str, group_id: str, value: object = None) -> object:
        future = asyncio.get_running_loop().create_future()
        await self.queue.put((op, group_id, value, future))
        return await future

    async def register(self, group_id: str, client) -> bool:
        return bool(await self._command("register", group_id, client))

    async def unregister(self, group_id: str, client) -> None:
        await self._command("unregister", group_id, client)

    async def broadcast(self, group_id: str, payload: bytes) -> int:
        return int(await self._command("broadcast", group_id, payload))

    async def snapshot(self, group_id: str) -> set:
        return await self._command("snapshot", group_id)

    async def room_count(self) -> int:
        return int(await self._command("room_count", ""))

    async def connection_count(self) -> int:
        return int(await self._command("connection_count", ""))

    async def dispatch(self, group_id: str, payload: bytes) -> None:
        if self.queue.qsize() >= BROADCAST_QUEUE_DEPTH:
            log.warning("[ws] broadcast queue full for group %s, dropping frame", group_id)
            return
        await self.broadcast(group_id, payload)

    def mark_dirty(self, group_id: str) -> None:
        self.dirty.add(group_id)

    async def _flush_presence(self) -> None:
        while True:
            await asyncio.sleep(PRESENCE_PUBLISH_INTERVAL)
            groups = tuple(self.dirty)
            self.dirty.clear()
            for group_id in groups:
                online = await self.bus.online_users(group_id)
                if online == self.last_sent.get(group_id):
                    continue
                self.last_sent[group_id] = online
                frame = {"type": "presence", "group_id": group_id, "online": online}
                await self.bus.publish(group_id, json.dumps(frame, separators=(",", ":")).encode())

    async def drain(self) -> None:
        clients: set = set()
        for room in tuple(self.rooms.values()):
            clients |= set(room)
        await asyncio.gather(
            *(client.force_close() for client in clients), return_exceptions=True
        )

    async def close(self) -> None:
        for task in (self.task, self.presence_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.rooms.clear()
