from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.bus import Bus
from app.config import Config
from app.db import create_pool, run_migrations
from app.group.routes import create_router as create_group_router
from app.message.routes import create_router as create_message_router
from app.middleware.cors import CorsMiddleware
from app.middleware.serverid import ServerIdMiddleware
from app.user.routes import create_router as create_user_router
from app.ws.handler import create_router as create_ws_router
from app.ws.hub import Hub

log = logging.getLogger(__name__)
SHUTDOWN_TIMEOUT = 15


def make_lifespan(config: Config):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = await create_pool(config.db_url)
        app.state.pool = pool
        await run_migrations(pool)
        bus = Bus(config.redis_addr)
        await bus.ping()
        app.state.bus = bus
        hub = Hub(bus, config.server_id)
        app.state.hub = hub
        bus.subscribe(lambda group_id, payload: app.state.dispatch(group_id, payload))
        app.state.dispatch = hub.dispatch
        try:
            yield
        finally:
            try:
                await asyncio.wait_for(hub.drain(), timeout=SHUTDOWN_TIMEOUT)
            except TimeoutError:
                log.warning("shutdown: timed out draining websocket clients")
            await hub.close()
            await bus.close()
            await pool.close()

    return lifespan


def create_app() -> FastAPI:
    config = Config.from_env()
    app = FastAPI(
        title="Distributed Real-Time Chat Platform", lifespan=make_lifespan(config)
    )
    app.state.config = config

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code, content={"error": exc.detail}, headers=exc.headers
        )

    app.add_middleware(ServerIdMiddleware, server_id=config.server_id)
    app.add_middleware(CorsMiddleware)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(create_user_router())
    app.include_router(create_group_router())
    app.include_router(create_message_router())
    app.include_router(create_ws_router())
    return app
