from __future__ import annotations

import time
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
    return token, jwt.decode(token, Config.from_env().jwt_secret, algorithms=["HS256"])["userID"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_group(client: TestClient, token: str, label: str) -> str:
    response = client.post("/api/group/", json={"name": label}, headers=auth(token))
    assert response.status_code == 201
    return response.json()["id"]


def test_create_group_adds_creator_as_member(client):
    token, user_id = make_user(client, "creator")
    group_id = create_group(client, token, "team")
    detail = client.get(f"/api/group/{group_id}", headers=auth(token)).json()
    assert [member["user_id"] for member in detail["members"]] == [user_id]


def test_list_returns_only_own_groups(client):
    token_a, _ = make_user(client, "lista")
    token_b, _ = make_user(client, "listb")
    group_a = create_group(client, token_a, "a-only")
    group_b = create_group(client, token_b, "b-only")
    ids_a = {group["id"] for group in client.get("/api/group/", headers=auth(token_a)).json()["groups"]}
    ids_b = {group["id"] for group in client.get("/api/group/", headers=auth(token_b)).json()["groups"]}
    assert group_a in ids_a and group_b not in ids_a
    assert group_b in ids_b and group_a not in ids_b


def test_available_groups_excludes_joined(client):
    token_a, _ = make_user(client, "availa")
    token_b, _ = make_user(client, "availb")
    group_id = create_group(client, token_a, "joinable")
    available = client.get(
        "/api/group/", params={"available": "true"}, headers=auth(token_b)
    ).json()["groups"]
    assert group_id in {group["id"] for group in available}
    available_a = client.get(
        "/api/group/", params={"available": "true"}, headers=auth(token_a)
    ).json()["groups"]
    assert group_id not in {group["id"] for group in available_a}


def test_join_is_idempotent(client):
    token_a, _ = make_user(client, "joinowner")
    token_b, user_b = make_user(client, "joiner")
    group_id = create_group(client, token_a, "shared")
    assert client.post(f"/api/group/{group_id}/join", headers=auth(token_b)).status_code == 200
    assert client.post(f"/api/group/{group_id}/join", headers=auth(token_b)).status_code == 200
    detail = client.get(f"/api/group/{group_id}", headers=auth(token_a)).json()
    assert [m["user_id"] for m in detail["members"]].count(user_b) == 1


def test_history_page_size_and_has_more(client):
    token, _ = make_user(client, "history")
    group_id = create_group(client, token, "busy")
    for index in range(60):
        response = client.post(
            f"/api/message/{group_id}", json={"content": f"msg-{index}"}, headers=auth(token)
        )
        assert response.status_code == 201
        time.sleep(0.001)
    page = client.get(
        f"/api/group/{group_id}/messages", params={"limit": 50}, headers=auth(token)
    ).json()
    assert len(page["messages"]) == 50
    assert page["has_more"] is True


def test_before_cursor_stable_when_new_message_arrives(client):
    token, _ = make_user(client, "cursor")
    group_id = create_group(client, token, "cursor-room")
    for index in range(60):
        assert (
            client.post(
                f"/api/message/{group_id}", json={"content": f"m-{index}"}, headers=auth(token)
            ).status_code
            == 201
        )
        time.sleep(0.001)
    first = client.get(
        f"/api/group/{group_id}/messages", params={"limit": 50}, headers=auth(token)
    ).json()
    before = first["messages"][-1]["created_at"]
    assert (
        client.post(
            f"/api/message/{group_id}", json={"content": "after-cursor"}, headers=auth(token)
        ).status_code
        == 201
    )
    second = client.get(
        f"/api/group/{group_id}/messages",
        params={"limit": 50, "before": before},
        headers=auth(token),
    ).json()
    assert len(second["messages"]) == 10
    assert second["has_more"] is False
    assert all(message["created_at"] < before for message in second["messages"])
    assert all(message["content"] != "after-cursor" for message in second["messages"])


def test_membership_matrix(client):
    token, _ = make_user(client, "gateowner")
    outsider, _ = make_user(client, "gateoutsider")
    group_id = create_group(client, token, "gated")
    assert client.get(f"/api/group/{group_id}").status_code == 401
    assert client.get(f"/api/group/{group_id}", headers=auth(outsider)).status_code == 403
    missing = str(uuid.uuid4())
    assert client.get(f"/api/group/{missing}", headers=auth(token)).status_code == 404
