from __future__ import annotations

import itertools
import json
import time
import uuid

import requests
import websocket
from locust import HttpUser, User, between, events, task

ACCOUNTS = 10
PASSWORD = "pw123"
TOKENS: list[str] = []
GROUPS: list[str] = []
COUNTER = itertools.count()


def provision(base_url: str) -> None:
    if TOKENS:
        return
    session = requests.Session()
    usernames = [f"locust_{uuid.uuid4().hex[:10]}_{index}" for index in range(ACCOUNTS)]
    for username in usernames:
        response = session.post(
            f"{base_url}/api/auth/signup",
            json={"user_name": username, "email": f"{username}@example.com", "password": PASSWORD},
            timeout=10,
        )
        response.raise_for_status()
    for username in usernames:
        response = session.post(
            f"{base_url}/api/auth/login",
            json={"user_name": username, "password": PASSWORD},
            timeout=10,
        )
        response.raise_for_status()
        token = response.json()["token"]
        TOKENS.append(token)
    for token in TOKENS:
        response = session.post(
            f"{base_url}/api/group/",
            json={"name": "locust-room"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        response.raise_for_status()
        GROUPS.append(response.json()["id"])


@events.test_start.add_listener
def on_test_start(environment, **kwargs) -> None:
    provision(environment.parsed_options.host or "http://localhost:8001")


def next_index() -> int:
    return next(COUNTER) % len(TOKENS)


class ChatHttpUser(HttpUser):
    weight = 1
    wait_time = between(1.0, 2.0)

    def on_start(self) -> None:
        self.index = next_index()
        self.client.headers.update({"Authorization": f"Bearer {TOKENS[self.index]}"})

    @task(3)
    def post_message(self) -> None:
        self.client.post(
            f"/api/message/{GROUPS[self.index]}",
            json={"content": f"locust-{uuid.uuid4().hex[:10]}"},
        )

    @task(2)
    def history(self) -> None:
        self.client.get(f"/api/group/{GROUPS[self.index]}/messages", params={"limit": 50})

    @task(1)
    def groups(self) -> None:
        self.client.get("/api/group/")


class ChatWsUser(User):
    weight = 3
    wait_time = between(1.0, 2.0)

    def on_start(self) -> None:
        base = self.environment.parsed_options.host or "http://localhost:8001"
        ws_base = base.replace("http://", "ws://").replace("https://", "wss://")
        self.index = next_index()
        self.socket = websocket.create_connection(
            f"{ws_base}/ws/groups/{GROUPS[self.index]}?token={TOKENS[self.index]}", timeout=10
        )
        for _ in range(2):
            self.socket.recv()

    @task
    def message_echo(self) -> None:
        client_msg_id = uuid.uuid4().hex
        exception = None
        started = time.perf_counter()
        try:
            self.socket.send(
                json.dumps(
                    {
                        "type": "message",
                        "content": f"locust-ws-{uuid.uuid4().hex[:10]}",
                        "client_msg_id": client_msg_id,
                    }
                )
            )
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                frame = json.loads(self.socket.recv())
                if frame.get("type") == "message" and frame.get("client_msg_id") == client_msg_id:
                    break
            else:
                raise TimeoutError("no echo within 10s")
        except (websocket.WebSocketException, TimeoutError, ValueError, OSError) as exc:
            exception = exc
        response_time = (time.perf_counter() - started) * 1000
        self.environment.events.request.fire(
            request_type="WS",
            name="message_echo",
            response_time=response_time,
            response_length=0,
            exception=exception,
            context={},
        )

    def on_stop(self) -> None:
        try:
            self.socket.close()
        except (websocket.WebSocketException, OSError, RuntimeError):
            pass
