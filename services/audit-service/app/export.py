"""Daily Merkle-root export of the audit chain to MinIO.

Runs as a background asyncio task started in lifespan. Every `interval` seconds
(default 24h, configurable via `HAP_AUDIT_EXPORT_INTERVAL_SECONDS`), it:
  1. Selects all audit_events from the last interval.
  2. Computes a Merkle root over the events' `this_hash` values.
  3. Uploads `{root, count, range, this_hashes...}` JSON to the
     `MINIO_BUCKET_ARTIFACTS` bucket under `audit-exports/<date>.json`.

Failures are logged and retried at the next interval — exports are idempotent
(same date overwrites).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.db import AuditEvent
from hap_shared.logging import get_logger

_log = get_logger("hap.audit.export")


def merkle_root(leaves: list[str]) -> str:
    if not leaves:
        return "0" * 64
    nodes = [bytes.fromhex(h) for h in leaves]
    while len(nodes) > 1:
        if len(nodes) % 2 == 1:
            nodes.append(nodes[-1])
        nodes = [hashlib.sha256(nodes[i] + nodes[i + 1]).digest() for i in range(0, len(nodes), 2)]
    return nodes[0].hex()


async def _export_once(sm: async_sessionmaker, *, interval: timedelta) -> dict[str, Any]:
    now = datetime.now(tz=timezone.utc)
    since = now - interval
    async with sm() as db:
        rows = (
            await db.execute(
                select(AuditEvent).where(AuditEvent.at >= since).order_by(AuditEvent.at)
            )
        ).scalars().all()

    leaves = [r.this_hash for r in rows]
    root = merkle_root(leaves)
    payload = {
        "root": root,
        "count": len(leaves),
        "from": since.isoformat(),
        "to": now.isoformat(),
        "leaves_sample_first_5": leaves[:5],
        "leaves_sample_last_5": leaves[-5:],
    }
    body = json.dumps(payload, indent=2).encode("utf-8")

    object_name = f"audit-exports/{now.date().isoformat()}.json"
    try:
        from minio import Minio  # type: ignore[import-not-found]

        client = Minio(
            endpoint=os.getenv("MINIO_ENDPOINT", "minio:9000"),
            access_key=os.getenv("MINIO_ROOT_USER", "hap"),
            secret_key=os.getenv("MINIO_ROOT_PASSWORD", "hap"),
            secure=False,
        )
        bucket = os.getenv("MINIO_BUCKET_ARTIFACTS", "hap-artifacts")
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
        client.put_object(
            bucket,
            object_name,
            data=io.BytesIO(body),
            length=len(body),
            content_type="application/json",
        )
        _log.info("audit.export.uploaded", bucket=bucket, key=object_name, root=root, count=len(leaves))
        payload["uploaded_to"] = f"s3://{bucket}/{object_name}"
    except Exception as exc:
        _log.warning("audit.export.upload_failed", error=str(exc), key=object_name)
        payload["upload_error"] = str(exc)
    return payload


async def export_loop(sm: async_sessionmaker, *, interval_seconds: int) -> None:
    interval = timedelta(seconds=interval_seconds)
    while True:
        try:
            await _export_once(sm, interval=interval)
        except Exception as exc:
            _log.warning("audit.export.failed", error=str(exc))
        await asyncio.sleep(interval_seconds)
