"""Structured JSON logging with redaction and request-scoped context."""

from __future__ import annotations

import logging
import re
import sys
from contextvars import ContextVar
from typing import Any

import structlog

_REDACT_KEYS = re.compile(
    r"(password|passwd|token|secret|api[_-]?key|authorization|cookie|set-cookie)",
    re.IGNORECASE,
)
_REDACT_VALUE_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]+"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
]

_log_context: ContextVar[dict[str, Any]] = ContextVar("hap_log_context", default={})


def bind_context(**values: Any) -> None:
    """Bind values onto the current logging context (request-scoped)."""
    current = dict(_log_context.get())
    current.update({k: v for k, v in values.items() if v is not None})
    _log_context.set(current)


def clear_context() -> None:
    _log_context.set({})


def _inject_context(_logger: Any, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    ctx = _log_context.get()
    if ctx:
        for k, v in ctx.items():
            event_dict.setdefault(k, v)
    return event_dict


def _redact(_logger: Any, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    def scrub(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                k: ("***REDACTED***" if _REDACT_KEYS.search(k) else scrub(v))
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [scrub(v) for v in value]
        if isinstance(value, str):
            redacted = value
            for pat in _REDACT_VALUE_PATTERNS:
                redacted = pat.sub("***REDACTED***", redacted)
            return redacted
        return value

    return scrub(event_dict)  # type: ignore[no-any-return]


def configure_logging(service_name: str, level: str = "INFO") -> None:
    """Idempotently configure stdlib + structlog for JSON output."""
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(message)s",
        stream=sys.stdout,
        force=True,
    )

    timestamper = structlog.processors.TimeStamper(fmt="iso", utc=True)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            timestamper,
            _inject_context,
            _redact,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    structlog.contextvars.bind_contextvars(service=service_name)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]
