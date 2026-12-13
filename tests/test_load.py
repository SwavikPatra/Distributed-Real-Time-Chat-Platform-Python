from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from loadtest.load import run_load

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def healthy(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture(scope="module")
def server():
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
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
            "3",
            "--timeout-graceful-shutdown",
            "15",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not healthy(url):
            time.sleep(0.1)
        assert healthy(url)
        yield url
    finally:
        process.terminate()
        try:
            process.wait(timeout=25)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


@pytest.fixture(scope="module")
def load_result(server, tmp_path_factory):
    metrics_path = tmp_path_factory.mktemp("load") / "results.json"
    return asyncio.run(run_load(server, 100, metrics_path))


def test_hundred_connections_exchange_one_message(load_result):
    assert load_result["connections"] == 100
    assert load_result["received"] == 100


def test_loss_is_zero_at_hundred_connections(load_result):
    assert load_result["loss_pct"] == 0


def test_metrics_report_is_written(load_result):
    path = Path(load_result["metrics_file"])
    assert path.exists()
    report = path.read_text()
    assert "p50_ms" in report and "p99_ms" in report and "memory_kb_per_conn" in report
