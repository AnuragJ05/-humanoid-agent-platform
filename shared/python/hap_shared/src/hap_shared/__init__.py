"""Shared utilities for HAP microservices."""

from hap_shared.config import BaseServiceSettings
from hap_shared.errors import (
    ApprovalRequiredError,
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    HAPError,
    NotFoundError,
    UpstreamError,
    ValidationError,
)
from hap_shared.logging import bind_context, configure_logging, get_logger
from hap_shared.realtime import RealtimeBus, channel_session, channel_user
from hap_shared.security.jwt import InternalToken, decode_internal_jwt, mint_internal_jwt
from hap_shared.security.principal import Principal

__all__ = [
    "ApprovalRequiredError",
    "AuthenticationError",
    "AuthorizationError",
    "BaseServiceSettings",
    "ConflictError",
    "HAPError",
    "InternalToken",
    "NotFoundError",
    "Principal",
    "RealtimeBus",
    "UpstreamError",
    "channel_session",
    "channel_user",
    "ValidationError",
    "bind_context",
    "configure_logging",
    "decode_internal_jwt",
    "get_logger",
    "mint_internal_jwt",
]
