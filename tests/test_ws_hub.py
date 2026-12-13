from __future__ import annotations

import asyncio
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from app.config import Config
from app.main import app
from app.ws.hub import Hub


class FakeBus:
    def __init__(self) -> None:
        self.published: list = []

    async def publish(self, group_id: str, payload: bytes) -> None:
        self.published.append((group_id, payload))

    async def online_users(self, group_id: str) -> list[str]:
        return []


class FakeClient:
    def __init__(self) -> None:
        self.send: asyncio.Queue = asyncio.Queue(maxsize=64)
        self.closed = False

    async def force_close(self) -> None:
        self.closed = True


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def name(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def make_user(client: TestClient, prefix: str) -> tuple[str, str, str]:
    username = name(prefix)
    assert (
        client.post(
            "/api/auth/signup",
            json={
                "user_name": username,
                "email": f"{username}@example.com",
                "password": "pw123",
            },
        ).status_code
        == 201
    )
    token = client.post(
        "/api/auth/login", json={"user_name": username, "password": "pw123"}
    ).json()["token"]
    user_id = jwt.decode(token, Config.from_env().jwt_secret, algorithms=["HS256"])["userID"]
    return token, user_id, username


def make_group(client: TestClient, token: str) -> str:
    response = client.post("/api/group/", json={"name": "ws-room"}, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 201
    return response.json()["id"]


def ws_url(group_id: str, token: str) -> str:
    return f"/ws/groups/{group_id}?token={token}"


def next_message(websocket) -> dict:
    for _ in range(10):
        frame = websocket.receive_json()
        if frame.get("type") == "message":
            return frame
    raise AssertionError("no message frame received")


def drain_initial(websocket) -> None:
    frames = [websocket.receive_json(), websocket.receive_json()]
    assert {frame["type"] for frame in frames} == {"presence", "server"}


async def test_concurrent_register_unregister_keeps_room_consistent():
    hub = Hub(FakeBus())
    try:
        first, second = FakeClient(), FakeClient()
        await asyncio.gather(
            hub.register("g", first),
            hub.register("g", second),
            hub.unregister("g", first),
            hub.register("g", first),
        )
        assert await hub.snapshot("g") == {first, second}
        assert await hub.connection_count() == 2
    finally:
        await hub.close()


async def test_broadcast_only_reaches_own_room():
    hub = Hub(FakeBus())
    try:
        a1, a2, b1 = FakeClient(), FakeClient(), FakeClient()
        await hub.register("A", a1)
        await hub.register("A", a2)
        await hub.register("B", b1)
        await hub.broadcast("A", b"payload")
        assert a1.send.get_nowait() == b"payload"
        assert a2.send.get_nowait() == b"payload"
        assert b1.send.empty()
    finally:
        await hub.close()


async def test_slow_client_is_evicted():
    hub = Hub(FakeBus())
    try:
        slow = FakeClient()
        await hub.register("g", slow)
        for _ in range(70):
            await hub.broadcast("g", b"frame")
        await asyncio.sleep(0)
        assert slow not in await hub.snapshot("g")
        assert slow.closed is True
    finally:
        await hub.close()


def test_non_member_rejected_before_upgrade(client):
    owner, _, _ = make_user(client, "wsowner")
    outsider, _, _ = make_user(client, "wsoutsider")
    group_id = make_group(client, owner)
    with pytest.raises((WebSocketDenialResponse, WebSocketDisconnect)) as info:
        with client.websocket_connect(ws_url(group_id, outsider)):
            pass
    if isinstance(info.value, WebSocketDisconnect):
        assert info.value.code == 4403
    else:
        assert info.value.status_code == 403


def test_sender_receives_own_echo_via_redis(client):
    sender, sender_id, sender_name = make_user(client, "wssender")
    other, _, _ = make_user(client, "wsother")
    group_id = make_group(client, sender)
    client.post(
        f"/api/group/{group_id}/join",
        headers={"Authorization": f"Bearer {other}"},
    )
    with (
        client.websocket_connect(ws_url(group_id, sender)) as sender_ws,
        client.websocket_connect(ws_url(group_id, other)) as other_ws,
    ):
        drain_initial(sender_ws)
        drain_initial(other_ws)
        sender_ws.send_json(
            {"type": "message", "content": "hello", "client_msg_id": "cm-1"}
        )
        from_sender = next_message(sender_ws)
        from_other = next_message(other_ws)
    assert from_sender == from_other
    assert from_sender["client_msg_id"] == "cm-1"
    assert from_sender["sender_id"] == sender_id
    assert from_sender["sender_name"] == sender_name


def test_hundred_sequential_messages_arrive_in_order(client):
    token, _, _ = make_user(client, "wsseq")
    group_id = make_group(client, token)
    with client.websocket_connect(ws_url(group_id, token)) as websocket:
        drain_initial(websocket)
        for index in range(100):
            websocket.send_json({"type": "message", "content": f"m-{index}"})
        frames = [next_message(websocket) for _ in range(100)]
    assert [frame["content"] for frame in frames] == [f"m-{index}" for index in range(100)]


def test_oversized_frame_is_rejected(client):
    token, _, _ = make_user(client, "wslong")
    group_id = make_group(client, token)
    with client.websocket_connect(ws_url(group_id, token)) as websocket:
        drain_initial(websocket)
        websocket.send_json({"type": "message", "content": "x" * 4001})
        frame = websocket.receive_json()
    assert frame == {"type": "error", "error": "message too long"}
