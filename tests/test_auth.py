from __future__ import annotations

import asyncio
import uuid

import asyncpg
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


def user_id_for(username: str) -> str:
    async def query() -> str:
        conn = await asyncpg.connect(Config.from_env().db_url)
        try:
            return str(await conn.fetchval("SELECT id FROM users WHERE username = $1", username))
        finally:
            await conn.close()

    return asyncio.run(query())


def test_signup_returns_201(client):
    username = name("signup")
    response = client.post(
        "/api/auth/signup",
        json={"user_name": username, "email": f"{username}@example.com", "password": "pw123"},
    )
    assert response.status_code == 201
    assert response.json() == {"Success": "User created successfully."}


def test_duplicate_username_and_email_return_409(client):
    username = name("dupe")
    body = {"user_name": username, "email": f"{username}@example.com", "password": "pw123"}
    assert client.post("/api/auth/signup", json=body).status_code == 201
    assert client.post("/api/auth/signup", json=body).status_code == 409
    other = {**body, "user_name": name("other")}
    assert client.post("/api/auth/signup", json=other).status_code == 409


def test_login_returns_200_with_jwt(client):
    username = name("login")
    client.post(
        "/api/auth/signup",
        json={"user_name": username, "email": f"{username}@example.com", "password": "pw123"},
    )
    response = client.post(
        "/api/auth/login", json={"user_name": username, "password": "pw123"}
    )
    assert response.status_code == 200
    assert response.json()["token"]


def test_wrong_password_returns_401(client):
    username = name("wrongpw")
    client.post(
        "/api/auth/signup",
        json={"user_name": username, "email": f"{username}@example.com", "password": "pw123"},
    )
    response = client.post(
        "/api/auth/login", json={"user_name": username, "password": "nope"}
    )
    assert response.status_code == 401


def test_protected_route_without_token_returns_401(client):
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert response.json() == {"error": "missing bearer token"}


def test_query_token_is_accepted(client):
    username = name("querytok")
    client.post(
        "/api/auth/signup",
        json={"user_name": username, "email": f"{username}@example.com", "password": "pw123"},
    )
    token = client.post(
        "/api/auth/login", json={"user_name": username, "password": "pw123"}
    ).json()["token"]
    assert client.get("/api/auth/me", params={"token": token}).json() == {
        "user_id": user_id_for(username)
    }
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_jwt_user_id_claim_matches_inserted_user(client):
    username = name("claim")
    client.post(
        "/api/auth/signup",
        json={"user_name": username, "email": f"{username}@example.com", "password": "pw123"},
    )
    token = client.post(
        "/api/auth/login", json={"user_name": username, "password": "pw123"}
    ).json()["token"]
    claims = jwt.decode(token, Config.from_env().jwt_secret, algorithms=["HS256"])
    assert claims["userID"] == user_id_for(username)
