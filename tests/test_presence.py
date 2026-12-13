from __future__ import annotations

import asyncio
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient

from app.bus import Bus
from app.config import Config
from app.main import app
from app.ws.client import Client


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


class FakeBus:
    def __init__(self) -> None:
        self.published: list = []

    async def publish(self, group_id: str, payload: bytes) -> None:
        self.published.append((group_id, payload))


def name(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def make_user(client: TestClient, prefix: str) -> tuple[str, str]:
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
    return token, user_id


def make_group(client: TestClient, token: str) -> str:
    response = client.post(
        "/api/group/", json={"name": "presence-room"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 201
    return response.json()["id"]


def ws_url(group_id: str, token: str) -> str:
    return f"/ws/groups/{group_id}?token={token}"


def online(group_id: str) -> list[str]:
    async def query() -> list[str]:
        bus = Bus(Config.from_env().redis_addr)
        try:
            return await bus.online_users(group_id)
        finally:
            await bus.close()

    return asyncio.run(query())


def wait_for(predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def drain_initial(websocket) -> None:
    frames = [websocket.receive_json(), websocket.receive_json()]
    assert {frame["type"] for frame in frames} == {"presence", "server"}


def next_of_type(websocket, frame_type: str) -> dict:
    for _ in range(10):
        frame = websocket.receive_json()
        if frame.get("type") == frame_type:
            return frame
    raise AssertionError(f"no {frame_type} frame received")


def test_two_connections_roster_size_two(client):
    first, _ = make_user(client, "pres1")
    second, _ = make_user(client, "pres2")
    group_id = make_group(client, first)
    client.post(f"/api/group/{group_id}/join", headers={"Authorization": f"Bearer {second}"})
    with (
        client.websocket_connect(ws_url(group_id, first)),
        client.websocket_connect(ws_url(group_id, second)),
    ):
        assert wait_for(lambda: len(online(group_id)) == 2)


def test_disconnect_shrinks_roster(client):
    first, _ = make_user(client, "pres3")
    second, _ = make_user(client, "pres4")
    group_id = make_group(client, first)
    client.post(f"/api/group/{group_id}/join", headers={"Authorization": f"Bearer {second}"})
    with client.websocket_connect(ws_url(group_id, first)):
        with client.websocket_connect(ws_url(group_id, second)):
            assert wait_for(lambda: len(online(group_id)) == 2)
        assert wait_for(lambda: len(online(group_id)) == 1)


def test_stale_scores_are_pruned():
    group_id = str(uuid.uuid4())

    async def seed() -> list[str]:
        bus = Bus(Config.from_env().redis_addr)
        try:
            await bus.client.zadd(
                f"presence:{group_id}", {f"{uuid.uuid4()}:{uuid.uuid4()}": int(time.time()) - 200}
            )
            return await bus.online_users(group_id)
        finally:
            await bus.close()

    assert asyncio.run(seed()) == []


def test_typing_frame_relayed_to_other_member(client):
    first, first_id = make_user(client, "typ1")
    second, _ = make_user(client, "typ2")
    group_id = make_group(client, first)
    client.post(f"/api/group/{group_id}/join", headers={"Authorization": f"Bearer {second}"})
    with (
        client.websocket_connect(ws_url(group_id, first)) as sender,
        client.websocket_connect(ws_url(group_id, second)) as receiver,
    ):
        drain_initial(sender)
        drain_initial(receiver)
        sender.send_json({"type": "typing"})
        frame = next_of_type(receiver, "typing")
    assert frame["user_id"] == first_id
    assert frame["group_id"] == group_id


async def test_second_typing_frame_inside_one_second_dropped():
    bus = FakeBus()
    client = Client(
        websocket=None,
        hub=None,
        bus=bus,
        messages=None,
        group_id="g",
        user_id="u",
        username="alice",
        server_id="",
    )
    client.relay_typing()
    client.relay_typing()
    await asyncio.sleep(0)
    assert len(bus.published) == 1
