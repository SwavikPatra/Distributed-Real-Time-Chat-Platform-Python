from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.group.repo import GroupRepo
from app.message.repo import MessageRepo
from app.message.service import MessageService
from app.middleware.auth import parse_token
from app.ws.client import Client, read_pump, write_pump


async def connect(websocket: WebSocket, raw_group_id: str) -> None:
    config = websocket.app.state.config
    user_id = parse_token(websocket.query_params.get("token", ""), config.jwt_secret)
    if user_id is None:
        await websocket.close(code=4401)
        return
    try:
        group_id = str(uuid.UUID(raw_group_id))
    except (ValueError, AttributeError, TypeError):
        await websocket.close(code=4400)
        return

    pool = websocket.app.state.pool
    username, is_member = await GroupRepo(pool).member_info(group_id, user_id)
    if not is_member:
        await websocket.close(code=4403)
        return

    await websocket.accept()
    hub = websocket.app.state.hub
    client = Client(
        websocket=websocket,
        hub=hub,
        bus=websocket.app.state.bus,
        messages=MessageService(MessageRepo(pool)),
        group_id=group_id,
        user_id=user_id,
        username=username,
        server_id=config.server_id,
    )
    await hub.register(group_id, client)
    await client.join_presence()
    client.send_server_id()
    write_task = asyncio.create_task(write_pump(client))
    try:
        await read_pump(client)
    except WebSocketDisconnect:
        pass
    finally:
        write_task.cancel()
        try:
            await write_task
        except asyncio.CancelledError:
            pass
        await hub.unregister(group_id, client)
        await client.leave_presence()
        await client.force_close()


def create_router() -> APIRouter:
    router = APIRouter()

    @router.websocket("/ws/groups/{group_id}")
    async def websocket_endpoint(websocket: WebSocket, group_id: str) -> None:
        await connect(websocket, group_id)

    return router
