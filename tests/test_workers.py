from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import asyncpg
import httpx
import jwt
import pytest
import redis
from websockets.sync.client import connect

from app.config import Config

ROOT = Path(__file__).resolve().parents[1]
REDIS = redis.Redis.from_url(f"redis://{Config.from_env().redis_addr}")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_server(port: int, workers: int) -> subprocess.Popen:
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--workers",
            str(workers),
            "--timeout-graceful-shutdown",
            "15",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_until(predicate, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


def healthy(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def subscriber_count() -> int:
    return sum(1 for client in REDIS.client_list() if client["cmd"] == "psubscribe")


def make_user(base: str, prefix: str) -> tuple[str, str]:
    username = f"{prefix}_{uuid.uuid4().hex[:12]}"
    response = httpx.post(
        f"{base}/api/auth/signup",
        json={"user_name": username, "email": f"{username}@example.com", "password": "pw123"},
        timeout=5,
    )
    assert response.status_code == 201
    token = httpx.post(
        f"{base}/api/auth/login",
        json={"user_name": username, "password": "pw123"},
        timeout=5,
    ).json()["token"]
    user_id = jwt.decode(token, Config.from_env().jwt_secret, algorithms=["HS256"])["userID"]
    return token, user_id


def make_group(base: str, token: str) -> str:
    response = httpx.post(
        f"{base}/api/group/",
        json={"name": "worker-room"},
        headers={"Authorization": f"Bearer {token}"},
        timeout=5,
    )
    assert response.status_code == 201
    return response.json()["id"]


def message_saved(group_id: str, content: str) -> bool:
    async def query() -> bool:
        conn = await asyncpg.connect(Config.from_env().db_url)
        try:
            return bool(
                await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM messages WHERE group_id = $1 AND content = $2)",
                    group_id,
                    content,
                )
            )
        finally:
            await conn.close()

    return asyncio.run(query())


def recv_message(websocket, expected_content: str) -> dict:
    for _ in range(10):
        frame = json.loads(websocket.recv(timeout=10))
        if frame.get("type") == "message" and frame.get("content") == expected_content:
            return frame
    raise AssertionError(f"message {expected_content!r} not received")


@pytest.fixture(scope="module")
def workers():
    port = free_port()
    baseline = subscriber_count()
    process = start_server(port, 3)
    try:
        assert wait_until(lambda: healthy(port))
        yield port, process, baseline
    finally:
        process.terminate()
        try:
            process.wait(timeout=25)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_three_workers_start_and_all_subscribe(workers):
    _, _, baseline = workers
    assert wait_until(lambda: subscriber_count() >= baseline + 3)


def test_kill_one_worker_mid_traffic_clients_still_receive(workers):
    port, process, _ = workers
    base = f"http://127.0.0.1:{port}"
    token, _ = make_user(base, "workeruser")
    group_id = make_group(base, token)
    uri = f"ws://127.0.0.1:{port}/ws/groups/{group_id}?token={token}"

    with connect(uri) as websocket:
        websocket.send(json.dumps({"type": "message", "content": "pre-kill"}))
        assert recv_message(websocket, "pre-kill")["content"] == "pre-kill"

    children = subprocess.check_output(["ps", "-o", "pid=", "--ppid", str(process.pid)]).split()
    assert children, "expected worker child processes"
    os.kill(int(children[0]), signal.SIGTERM)
    assert wait_until(lambda: healthy(port))

    with connect(uri) as websocket:
        websocket.send(json.dumps({"type": "message", "content": "post-kill"}))
        assert recv_message(websocket, "post-kill")["content"] == "post-kill"


def test_sigterm_drains_inflight_before_closing():
    port = free_port()
    process = start_server(port, 1)
    try:
        assert wait_until(lambda: healthy(port))
        base = f"http://127.0.0.1:{port}"
        token, _ = make_user(base, "shutdownuser")
        group_id = make_group(base, token)
        uri = f"ws://127.0.0.1:{port}/ws/groups/{group_id}?token={token}"
        with connect(uri) as websocket:
            websocket.send(json.dumps({"type": "message", "content": "in-flight"}))
            assert recv_message(websocket, "in-flight")["content"] == "in-flight"
            process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=20) in (0, -signal.SIGTERM)
        assert message_saved(group_id, "in-flight")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
