"""Single error hierarchy for the platform.

FastAPI exception handlers turn these into RFC 7807 problem+json responses.
"""

from __future__ import annotations

from typing import Any


class HAPError(Exception):
    """Base for all HAP errors."""

    status_code: int = 500
    code: str = "hap.internal_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        self.details = details or {}

    def to_problem(self) -> dict[str, Any]:
        return {
            "type": f"https://hap.errors/{self.code}",
            "title": self.code,
            "status": self.status_code,
            "detail": self.message,
            **({"details": self.details} if self.details else {}),
        }


class ValidationError(HAPError):
    status_code = 400
    code = "hap.validation_error"


class AuthenticationError(HAPError):
    status_code = 401
    code = "hap.authentication_error"


class AuthorizationError(HAPError):
    status_code = 403
    code = "hap.authorization_error"


class NotFoundError(HAPError):
    status_code = 404
    code = "hap.not_found"


class ConflictError(HAPError):
    status_code = 409
    code = "hap.conflict"


class ApprovalRequiredError(HAPError):
    """Raised when an action needs human approval before it can run."""

    status_code = 428
    code = "hap.approval_required"


class UpstreamError(HAPError):
    status_code = 502
    code = "hap.upstream_error"
