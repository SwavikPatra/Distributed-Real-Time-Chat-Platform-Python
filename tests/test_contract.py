from __future__ import annotations

import uuid

import jwt
import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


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
        "/api/group/", json={"name": "contract-room"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 201
    return response.json()["id"]


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def ws_url(group_id: str, token: str) -> str:
    return f"/ws/groups/{group_id}?token={token}"


def next_of_type(websocket, frame_type: str) -> dict:
    for _ in range(10):
        frame = websocket.receive_json()
        if frame.get("type") == frame_type:
            return frame
    raise AssertionError(f"no {frame_type} frame received")


def drain_initial(websocket) -> list[dict]:
    return [websocket.receive_json(), websocket.receive_json()]


def test_signup_group_two_sockets_message_history(client):
    first, first_id = make_user(client, "c1")
    second, _ = make_user(client, "c2")
    group_id = make_group(client, first)
    client.post(f"/api/group/{group_id}/join", headers=headers(second))
    with (
        client.websocket_connect(ws_url(group_id, first)) as first_ws,
        client.websocket_connect(ws_url(group_id, second)) as second_ws,
    ):
        drain_initial(first_ws)
        drain_initial(second_ws)
        first_ws.send_json(
            {"type": "message", "content": "end-to-end", "client_msg_id": "cm-e2e"}
        )
        delivered = next_of_type(second_ws, "message")
    assert delivered["sender_id"] == first_id
    assert delivered["client_msg_id"] == "cm-e2e"

    history = client.get(
        f"/api/group/{group_id}/messages", params={"limit": 50}, headers=headers(first)
    ).json()
    assert any(
        message["id"] == delivered["id"]
        and message["content"] == "end-to-end"
        and message["created_at"] == delivered["created_at"]
        for message in history["messages"]
    )


def test_reconnect_flushes_outbox_and_backfills_history(client):
    token, _ = make_user(client, "c3")
    group_id = make_group(client, token)
    with client.websocket_connect(ws_url(group_id, token)) as websocket:
        drain_initial(websocket)
        websocket.send_json({"type": "message", "content": "before-drop"})
        first_frame = next_of_type(websocket, "message")

    outbox = {"type": "message", "content": "queued-while-offline", "client_msg_id": "cm-outbox"}
    with client.websocket_connect(ws_url(group_id, token)) as websocket:
        drain_initial(websocket)
        websocket.send_json(outbox)
        replayed = next_of_type(websocket, "message")

    backfill = client.get(
        f"/api/group/{group_id}/messages", params={"limit": 50}, headers=headers(token)
    ).json()
    contents = [message["content"] for message in backfill["messages"]]
    assert "before-drop" in contents and first_frame["content"] == "before-drop"
    assert "queued-while-offline" in contents
    assert replayed["client_msg_id"] == "cm-outbox"


def test_every_emitted_frame_matches_protocol_keys(client):
    token, _ = make_user(client, "c4")
    group_id = make_group(client, token)
    expected: dict[str, set[str]] = {
        "message": {"type", "id", "group_id", "sender_id", "content", "created_at"},
        "presence": {"type", "group_id", "online"},
        "typing": {"type", "group_id", "user_id", "username"},
        "server": {"type", "server_id"},
        "error": {"type", "error"},
    }
    with client.websocket_connect(ws_url(group_id, token)) as websocket:
        frames = drain_initial(websocket)
        websocket.send_json({"type": "message", "content": "keys"})
        frames.append(next_of_type(websocket, "message"))
        websocket.send_json({"type": "typing"})
        frames.append(next_of_type(websocket, "typing"))
        websocket.send_json({"type": "message", "content": "   "})
        frames.append(next_of_type(websocket, "error"))

    seen = set()
    for frame in frames:
        frame_type = frame["type"]
        seen.add(frame_type)
        keys = set(frame)
        assert expected[frame_type] <= keys
        extra = keys - expected[frame_type]
        assert extra <= ({"sender_name", "client_msg_id"} if frame_type == "message" else set())
    assert seen == set(expected)
