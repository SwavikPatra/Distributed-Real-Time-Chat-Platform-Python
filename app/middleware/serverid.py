from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class ServerIdMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, server_id: str) -> None:
        super().__init__(app)
        self.server_id = server_id

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Server-ID"] = self.server_id
        return response
