"""Request-scoped context middleware: request_id, trace ids, user binding."""

from __future__ import annotations

import time
import uuid
from typing import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from hap_shared.logging import bind_context, clear_context, get_logger

_log = get_logger("hap.middleware")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Adds X-Request-ID, binds it to the log context, and emits an access log."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        bind_context(request_id=request_id, path=request.url.path, method=request.method)

        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            _log.exception("request.failed")
            clear_context()
            raise
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Request-ID"] = request_id
        _log.info(
            "request.completed",
            status=response.status_code,
            elapsed_ms=round(elapsed_ms, 2),
        )
        clear_context()
        return response
