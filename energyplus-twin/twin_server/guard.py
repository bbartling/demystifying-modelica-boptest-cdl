"""Checks before a request reaches a route: its size, and whether another web site sent it."""
from __future__ import annotations

import json
from typing import Callable

from starlette.exceptions import HTTPException

SAFE = ("GET", "HEAD", "OPTIONS")


class RequestGuard:
    """Plain ASGI middleware. The body is counted while it arrives, because Content-Length can be missing or wrong."""

    def __init__(self, app, max_bytes: int, origin_allowed: Callable[[str, str], bool]):
        self.app, self.max_bytes, self.origin_allowed = app, max_bytes, origin_allowed

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.lower(): v.decode("latin-1") for k, v in scope["headers"]}
        origin = headers.get(b"origin")
        if origin and scope["method"] not in SAFE and not self.origin_allowed(origin, headers.get(b"host", "")):
            return await self._refuse(send, 403, "origin", f"pages of {origin[:200]} may not change this server; add the origin to TWIN_CORS")
        length = headers.get(b"content-length", "")
        too_large = f"the request is larger than {self.max_bytes} bytes"
        if length.isdigit() and int(length) > self.max_bytes:
            return await self._refuse(send, 413, "too large", too_large)
        seen = 0

        async def counted():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > self.max_bytes:
                raise HTTPException(413, {"error": "too large", "detail": too_large})
            return message

        await self.app(scope, counted, send)

    @staticmethod
    async def _refuse(send, status: int, error: str, detail: str) -> None:
        body = json.dumps({"error": error, "detail": detail}).encode()
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
