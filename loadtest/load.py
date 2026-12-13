from __future__ import annotations

import argparse
import asyncio
import json
import resource
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
import websockets

DEFAULT_METRICS = Path(__file__).with_name("results.json")


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * fraction))
    return round(ordered[index], 2)


async def run_load(api_url: str, count: int, metrics_path: Path = DEFAULT_METRICS) -> dict:
    username = f"load_{uuid.uuid4().hex[:12]}"
    async with httpx.AsyncClient(base_url=api_url, timeout=10) as http:
        response = await http.post(
            "/api/auth/signup",
            json={"user_name": username, "email": f"{username}@example.com", "password": "pw123"},
        )
        response.raise_for_status()
        token = (
            await http.post(
                "/api/auth/login", json={"user_name": username, "password": "pw123"}
            )
        ).json()["token"]
        group_id = (
            await http.post(
                "/api/group/",
                json={"name": "load-room"},
                headers={"Authorization": f"Bearer {token}"},
            )
        ).json()["id"]

    ws_url = api_url.replace("http://", "ws://").replace("https://", "wss://")
    endpoint = f"{ws_url}/ws/groups/{group_id}?token={token}"
    latencies: list[float] = []

    async def one_connection(index: int) -> None:
        client_msg_id = f"load-{uuid.uuid4().hex}-{index}"
        async with websockets.connect(endpoint, max_size=None) as socket:
            started = time.perf_counter()
            await socket.send(
                json.dumps(
                    {"type": "message", "content": f"load-{index}", "client_msg_id": client_msg_id}
                )
            )
            while True:
                frame = json.loads(await asyncio.wait_for(socket.recv(), timeout=20))
                if (
                    frame.get("type") == "message"
                    and frame.get("client_msg_id") == client_msg_id
                ):
                    latencies.append((time.perf_counter() - started) * 1000)
                    return

    started_at = time.perf_counter()
    await asyncio.gather(*(one_connection(index) for index in range(count)))
    elapsed = time.perf_counter() - started_at
    loss = round((count - len(latencies)) / count * 100, 2)
    memory_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    metrics = {
        "generated_at": datetime.now(UTC).isoformat(),
        "connections": count,
        "received": len(latencies),
        "loss_pct": loss,
        "p50_ms": percentile(latencies, 0.5),
        "p99_ms": percentile(latencies, 0.99),
        "elapsed_s": round(elapsed, 2),
        "memory_kb_per_conn": round(memory_kb / count, 2),
        "metrics_file": str(metrics_path),
    }
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Small asyncio WebSocket load generator")
    parser.add_argument("--url", default="http://localhost:8001")
    parser.add_argument("--counts", default="100,1000,5000,10000")
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    args = parser.parse_args()
    for raw in args.counts.split(","):
        count = int(raw)
        metrics = asyncio.run(run_load(args.url, count, args.metrics))
        print(json.dumps(metrics))


if __name__ == "__main__":
    main()
