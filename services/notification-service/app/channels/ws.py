"""WebSocket channel — publishes the envelope on the user's realtime channel.

The frontend already subscribes via `useRealtime()` (see `frontend/src/realtime/`),
so this is the lowest-friction way to surface notifications inside the app.

Target convention: `tenant_id:user_id` (matches `hap_shared.realtime.channel_user`).
"""

from __future__ import annotations

from app.channels.base import DeliveryResult, NotificationEnvelope


class WSChannel:
    name = "ws"

    def __init__(self, bus) -> None:  # bus: hap_shared.realtime.RealtimeBus
        self._bus = bus

    @property
    def live(self) -> bool:
        return True

    async def send(self, envelope: NotificationEnvelope) -> DeliveryResult:
        target = envelope.target or ""
        if ":" not in target:
            return DeliveryResult(
                ok=False, channel=self.name, target=target,
                detail="target must be 'tenant_id:user_id'", transient=False,
            )
        tenant, _, user = target.partition(":")
        try:
            from hap_shared.realtime import channel_user  # type: ignore[import-not-found]

            channel = channel_user(tenant, user)
        except Exception:
            # Fallback that mirrors hap_shared.realtime.channel_user. Lets unit
            # tests that stub the bus run without the full service runtime.
            channel = f"hap:rt:{tenant}:u:{user}"

        try:
            await self._bus.publish(
                channel,
                {
                    "type": "notification",
                    "event": envelope.event,
                    "severity": envelope.severity,
                    "subject": envelope.subject,
                    "body": envelope.body_text,
                    "context": envelope.context,
                },
            )
            return DeliveryResult(ok=True, channel=self.name, target=target, detail="published")
        except Exception as exc:
            return DeliveryResult(
                ok=False, channel=self.name, target=target,
                detail=str(exc), transient=True,
            )


__all__ = ["WSChannel"]
