from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid

from fastapi import WebSocket, WebSocketDisconnect

from app.bus import Bus
from app.message.service import MessageService
from app.ws.hub import SEND_BUFFER, Hub

log = logging.getLogger(__name__)

WRITE_WAIT = 10
PONG_WAIT = 60
PING_PERIOD = (PONG_WAIT * 9) // 10
MAX_MESSAGE_SIZE = 4096
MAX_CONTENT_LENGTH = 4000
TYPING_THROTTLE = 1.0

CLOSE_ERRORS = (WebSocketDisconnect, RuntimeError, OSError)


class Client:
    def __init__(
        self,
        websocket: WebSocket,
        hub: Hub,
        bus: Bus,
        messages: MessageService,
        group_id: str,
        user_id: str,
        username: str,
        server_id: str,
    ) -> None:
        self.websocket = websocket
        self.hub = hub
        self.bus = bus
        self.messages = messages
        self.group_id = group_id
        self.user_id = user_id
        self.username = username
        self.conn_id = str(uuid.uuid4())
        self.server_id = server_id
        self.send: asyncio.Queue[bytes] = asyncio.Queue(maxsize=SEND_BUFFER)
        self.last_typing = 0.0
        self.closed = False

    def enqueue(self, frame: dict) -> None:
        payload = json.dumps(frame, separators=(",", ":"), default=str).encode()
        try:
            self.send.put_nowait(payload)
        except asyncio.QueueFull:
            log.warning("[ws] slow client dropped frame in group %s", self.group_id)

    def send_error(self, detail: str) -> None:
        self.enqueue({"type": "error", "error": detail})

    def send_server_id(self) -> None:
        if self.server_id:
            self.enqueue({"type": "server", "server_id": self.server_id})

    def encode_message(self, saved, client_msg_id: str) -> bytes:
        data = saved.model_dump(mode="json")
        frame = {
            "type": "message",
            "id": data["id"],
            "group_id": data["group_id"],
            "sender_id": data["sender_id"],
            "content": data["content"],
            "created_at": data["created_at"],
        }
        if self.username:
            frame["sender_name"] = self.username
        if client_msg_id:
            frame["client_msg_id"] = client_msg_id
        return json.dumps(frame, separators=(",", ":")).encode()

    def relay_typing(self) -> None:
        now = time.monotonic()
        if now - self.last_typing < TYPING_THROTTLE:
            return
        self.last_typing = now
        frame = {
            "type": "typing",
            "group_id": self.group_id,
            "user_id": self.user_id,
            "username": self.username,
        }
        asyncio.create_task(self.bus.publish(self.group_id, json.dumps(frame).encode()))

    async def join_presence(self) -> None:
        await self.bus.add_presence(self.group_id, self.user_id, self.conn_id)
        online = await self.bus.online_users(self.group_id)
        self.enqueue({"type": "presence", "group_id": self.group_id, "online": online})
        self.hub.mark_dirty(self.group_id)

    async def leave_presence(self) -> None:
        await self.bus.remove_presence(self.group_id, self.user_id, self.conn_id)
        self.hub.mark_dirty(self.group_id)

    async def force_close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            await self.websocket.close(code=1008)
        except CLOSE_ERRORS:
            pass


async def read_pump(client: Client) -> None:
    websocket = client.websocket
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            raw = message.get("text")
            if raw is None:
                data = message.get("bytes")
                if data is None:
                    continue
                if len(data) > MAX_MESSAGE_SIZE:
                    client.send_error("message too long")
                    continue
                raw = data.decode("utf-8", errors="replace")
            if len(raw.encode("utf-8")) > MAX_MESSAGE_SIZE:
                client.send_error("message too long")
                continue
            try:
                inbound = json.loads(raw)
            except (ValueError, TypeError):
                client.send_error("malformed message")
                continue
            if not isinstance(inbound, dict):
                client.send_error("malformed message")
                continue
            if inbound.get("type") == "typing":
                client.relay_typing()
                continue
            if inbound.get("type") != "message":
                continue
            content = inbound.get("content")
            if not isinstance(content, str):
                client.send_error("malformed message")
                continue
            content = content.strip()
            if not content:
                client.send_error("empty message")
                continue
            if len(content) > MAX_CONTENT_LENGTH:
                client.send_error("message too long")
                continue
            client_msg_id = inbound.get("client_msg_id")
            if not isinstance(client_msg_id, str):
                client_msg_id = ""
            saved = await client.messages.save(client.group_id, client.user_id, content)
            await client.bus.publish(
                client.group_id, client.encode_message(saved, client_msg_id)
            )
    except CLOSE_ERRORS:
        pass
    finally:
        await client.hub.unregister(client.group_id, client)
        await client.leave_presence()


async def write_pump(client: Client) -> None:
    websocket = client.websocket
    try:
        while True:
            try:
                payload = await asyncio.wait_for(client.send.get(), timeout=PING_PERIOD)
            except TimeoutError:
                await client.bus.add_presence(client.group_id, client.user_id, client.conn_id)
                await asyncio.wait_for(
                    websocket.send_text('{"type":"ping"}'), timeout=WRITE_WAIT
                )
                continue
            if client.closed:
                break
            await asyncio.wait_for(websocket.send_text(payload.decode()), timeout=WRITE_WAIT)
    except CLOSE_ERRORS:
        pass
