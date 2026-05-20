"""Email channel — uses aiosmtplib if SMTP_HOST is set, mock otherwise.

Live mode env:
    SMTP_HOST          required
    SMTP_PORT          default 587
    SMTP_USERNAME      optional (anonymous if missing)
    SMTP_PASSWORD      optional
    SMTP_FROM          required (sender address)
    SMTP_USE_TLS       "true" / "false" (default "true")
    SMTP_TIMEOUT       seconds (default 10)
"""

from __future__ import annotations

import os
from email.message import EmailMessage
from typing import Any

from app.channels.base import DeliveryResult, NotificationEnvelope


class EmailChannel:
    name = "email"

    def __init__(self) -> None:
        self._host = os.getenv("SMTP_HOST")
        self._port = int(os.getenv("SMTP_PORT", "587"))
        self._user = os.getenv("SMTP_USERNAME")
        self._pass = os.getenv("SMTP_PASSWORD")
        self._from = os.getenv("SMTP_FROM", "hap@localhost")
        self._tls = (os.getenv("SMTP_USE_TLS", "true").lower() == "true")
        self._timeout = float(os.getenv("SMTP_TIMEOUT", "10"))

    @property
    def live(self) -> bool:
        return bool(self._host)

    async def send(self, envelope: NotificationEnvelope) -> DeliveryResult:
        if not envelope.target or "@" not in envelope.target:
            return DeliveryResult(
                ok=False, channel=self.name, target=envelope.target,
                detail="invalid email address", transient=False,
            )

        msg = self._build_message(envelope)

        if not self.live:
            return DeliveryResult(
                ok=True, channel=self.name, target=envelope.target,
                detail="mock",
                extra={"mock": True, "subject": envelope.subject, "from": self._from},
            )

        try:
            import aiosmtplib  # type: ignore[import-not-found]

            await aiosmtplib.send(
                msg,
                hostname=self._host,
                port=self._port,
                username=self._user,
                password=self._pass,
                start_tls=self._tls,
                timeout=self._timeout,
            )
            return DeliveryResult(ok=True, channel=self.name, target=envelope.target, detail="ok")
        except ImportError as exc:
            return DeliveryResult(
                ok=False, channel=self.name, target=envelope.target,
                detail=f"aiosmtplib not installed: {exc}", transient=False,
            )
        except Exception as exc:
            return DeliveryResult(
                ok=False, channel=self.name, target=envelope.target,
                detail=str(exc), transient=_is_transient_smtp(exc),
            )

    def _build_message(self, env: NotificationEnvelope) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = self._from
        msg["To"] = env.target
        msg["Subject"] = f"[{env.severity.upper()}] {env.subject}"
        msg.set_content(env.body_text or "")
        if env.body_html:
            msg.add_alternative(env.body_html, subtype="html")
        msg["X-HAP-Event"] = env.event
        if env.request_id:
            msg["X-Request-Id"] = env.request_id
        return msg


def _is_transient_smtp(exc: Any) -> bool:
    """SMTP 4xx and timeouts are retryable. 5xx and auth errors are not."""
    msg = str(exc).lower()
    if "timeout" in msg or "timed out" in msg:
        return True
    code = getattr(exc, "code", None) or getattr(exc, "smtp_code", None)
    if isinstance(code, int):
        return 400 <= code < 500
    if "421" in msg or "450" in msg or "451" in msg or "452" in msg:
        return True
    return False


__all__ = ["EmailChannel"]
