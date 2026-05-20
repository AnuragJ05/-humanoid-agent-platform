"""Resolve a `Principal` (string slugs) to concrete tenant/user UUIDs.

Auto-creates the user on first sight (dev convenience; in prod the user is
provisioned by the auth-service on first OIDC login).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.db.models import Tenant, User
from hap_shared.errors import NotFoundError
from hap_shared.security.principal import Principal


class IdentityResolver:
    def __init__(self, sessionmaker: async_sessionmaker) -> None:
        self._sm = sessionmaker
        self._tenant_cache: dict[str, uuid.UUID] = {}
        self._user_cache: dict[tuple[uuid.UUID, str], uuid.UUID] = {}

    async def tenant_uuid(self, slug_or_uuid: str) -> uuid.UUID:
        try:
            return uuid.UUID(slug_or_uuid)
        except (ValueError, TypeError):
            pass
        if slug_or_uuid in self._tenant_cache:
            return self._tenant_cache[slug_or_uuid]
        async with self._sm() as db:
            row = await db.scalar(select(Tenant).where(Tenant.slug == slug_or_uuid))
            if row is None:
                raise NotFoundError(f"Tenant not found: {slug_or_uuid}")
            self._tenant_cache[slug_or_uuid] = row.id
            return row.id

    async def user_uuid(
        self,
        *,
        tenant_uuid: uuid.UUID,
        sso_subject: str,
        email: str | None = None,
        display_name: str | None = None,
    ) -> uuid.UUID:
        # Accept either a real UUID or a dev string identifier.
        try:
            return uuid.UUID(sso_subject)
        except (ValueError, TypeError):
            pass

        cache_key = (tenant_uuid, sso_subject)
        if cache_key in self._user_cache:
            return self._user_cache[cache_key]

        async with self._sm() as db:
            row = await db.scalar(
                select(User).where(
                    User.tenant_id == tenant_uuid, User.sso_subject == sso_subject
                )
            )
            if row is None:
                row = User(
                    tenant_id=tenant_uuid,
                    sso_subject=sso_subject,
                    email=email or f"{sso_subject}@dev.local",
                    display_name=display_name or sso_subject,
                )
                db.add(row)
                await db.commit()
                await db.refresh(row)
            self._user_cache[cache_key] = row.id
            return row.id

    async def resolve(self, principal: Principal) -> tuple[uuid.UUID, uuid.UUID]:
        tid = await self.tenant_uuid(principal.tenant_id)
        uid = await self.user_uuid(
            tenant_uuid=tid,
            sso_subject=principal.user_id,
            email=principal.email,
            display_name=principal.display_name,
        )
        return tid, uid
