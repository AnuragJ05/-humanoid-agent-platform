"""Factory that builds a FastAPI app pre-wired with HAP defaults.

Every service should do:

    from hap_shared.fastapi import create_app
    app = create_app(service_name="my-service", version="0.1.0")
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.responses import Response

try:
    from prometheus_fastapi_instrumentator import Instrumentator  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    Instrumentator = None  # type: ignore[assignment]

from hap_shared.config import get_settings
from hap_shared.errors import HAPError
from hap_shared.fastapi.middleware import RequestContextMiddleware
from hap_shared.logging import configure_logging, get_logger


def create_app(
    *,
    service_name: str,
    version: str = "0.1.0",
    description: str = "",
    extra_lifespan: Any = None,
) -> FastAPI:
    settings = get_settings()
    configure_logging(service_name=service_name, level=settings.log_level)
    log = get_logger(service_name)

    app = FastAPI(
        title=service_name,
        version=version,
        description=description or f"{service_name} for the HAP platform.",
        lifespan=extra_lifespan,
    )

    app.add_middleware(RequestContextMiddleware)

    if Instrumentator is not None:
        Instrumentator(
            should_group_status_codes=True,
            should_ignore_untemplated=True,
            excluded_handlers=["/healthz", "/readyz", "/metrics"],
        ).instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

    @app.exception_handler(HAPError)
    async def _hap_error_handler(_: Request, exc: HAPError) -> JSONResponse:
        log.warning("request.error", code=exc.code, status=exc.status_code, detail=exc.message)
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_problem(),
            media_type="application/problem+json",
        )

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": service_name}

    @app.get("/readyz", include_in_schema=False)
    async def readyz() -> dict[str, str]:
        return {"status": "ready", "service": service_name}

    if Instrumentator is None:
        @app.get("/metrics", include_in_schema=False)
        async def metrics() -> Response:
            return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
