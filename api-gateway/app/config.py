"""API Gateway settings."""

from __future__ import annotations

from pydantic import Field

from hap_shared.config import BaseServiceSettings


class GatewaySettings(BaseServiceSettings):
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:8080",
            "http://localhost:5173",
            "http://127.0.0.1:8080",
            "http://127.0.0.1:5173",
            "http://[::1]:8080",
            "http://[::1]:5173",
        ],
        alias="HAP_GATEWAY_CORS_ORIGINS",
    )
    rate_limit_per_minute: int = Field(default=120, alias="HAP_GATEWAY_RATE_LIMIT_PER_MINUTE")
    request_timeout_seconds: float = Field(default=30.0, alias="HAP_GATEWAY_REQUEST_TIMEOUT")


def get_gateway_settings() -> GatewaySettings:
    return GatewaySettings()  # type: ignore[call-arg]
