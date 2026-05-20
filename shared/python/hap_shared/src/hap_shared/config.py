"""Base settings every HAP service inherits.

Subclasses simply add service-specific fields. All settings are read from env
vars (12-factor) and validated via pydantic.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseServiceSettings(BaseSettings):
    """Settings shared by every microservice."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ── Identity ────────────────────────────────────────────────────────
    service_name: str = Field(default="hap-service", alias="HAP_SERVICE_NAME")
    env: Literal["dev", "staging", "prod", "test"] = Field(default="dev", alias="HAP_ENV")
    log_level: str = Field(default="INFO", alias="HAP_LOG_LEVEL")
    tenant_default: str = Field(default="default", alias="HAP_TENANT_DEFAULT")

    # ── Postgres ────────────────────────────────────────────────────────
    postgres_host: str = Field(default="postgres", alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    postgres_user: str = Field(default="hap", alias="POSTGRES_USER")
    postgres_password: str = Field(default="hap", alias="POSTGRES_PASSWORD")
    postgres_db: str = Field(default="hap", alias="POSTGRES_DB")

    # ── Redis ───────────────────────────────────────────────────────────
    redis_host: str = Field(default="redis", alias="REDIS_HOST")
    redis_port: int = Field(default=6379, alias="REDIS_PORT")

    # ── Internal JWT ────────────────────────────────────────────────────
    internal_jwt_secret: str = Field(
        default="dev-internal-jwt-secret-change-me", alias="HAP_INTERNAL_JWT_SECRET"
    )
    internal_jwt_alg: str = Field(default="HS256", alias="HAP_INTERNAL_JWT_ALG")
    internal_jwt_ttl_seconds: int = Field(default=300, alias="HAP_INTERNAL_JWT_TTL_SECONDS")

    # ── Keycloak ────────────────────────────────────────────────────────
    keycloak_issuer: str = Field(
        default="http://keycloak:8080/realms/hap", alias="KEYCLOAK_ISSUER"
    )
    keycloak_client_id: str = Field(default="hap-frontend", alias="KEYCLOAK_CLIENT_ID")

    # ── Service URLs ────────────────────────────────────────────────────
    auth_service_url: str = Field(default="http://auth-service:8001", alias="AUTH_SERVICE_URL")
    agent_service_url: str = Field(default="http://agent-service:8002", alias="AGENT_SERVICE_URL")
    execution_service_url: str = Field(
        default="http://execution-service:8003", alias="EXECUTION_SERVICE_URL"
    )
    security_service_url: str = Field(
        default="http://security-service:8004", alias="SECURITY_SERVICE_URL"
    )
    memory_service_url: str = Field(
        default="http://memory-service:8005", alias="MEMORY_SERVICE_URL"
    )
    voice_service_url: str = Field(default="http://voice-service:8006", alias="VOICE_SERVICE_URL")
    audit_service_url: str = Field(default="http://audit-service:8007", alias="AUDIT_SERVICE_URL")
    notification_service_url: str = Field(
        default="http://notification-service:8008", alias="NOTIFICATION_SERVICE_URL"
    )
    tool_connector_service_url: str = Field(
        default="http://tool-connector-service:8009", alias="TOOL_CONNECTOR_SERVICE_URL"
    )

    # ── Observability ───────────────────────────────────────────────────
    otel_endpoint: str = Field(
        default="http://otel-collector:4317", alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )

    # ── Approval thresholds ─────────────────────────────────────────────
    risk_threshold_auto: int = Field(default=10, alias="HAP_RISK_THRESHOLD_AUTO")
    risk_threshold_assisted: int = Field(default=40, alias="HAP_RISK_THRESHOLD_ASSISTED")
    two_person_threshold: int = Field(default=70, alias="HAP_TWO_PERSON_THRESHOLD")

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/0"


@lru_cache(maxsize=1)
def get_settings() -> BaseServiceSettings:
    return BaseServiceSettings()
