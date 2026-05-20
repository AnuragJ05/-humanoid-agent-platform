"""In-memory recent-runs ring buffer.

Powers `GET /runs` (UI Execution Console). One entry per `/run` invocation,
newest first. Bounded so a busy service doesn't grow unboundedly.
"""

from __future__ import annotations

import os
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class RunRecord:
    id: str
    at: float
    capability: str
    args_summary: dict[str, Any]
    ok: bool
    duration_ms: int
    detail: str
    user_id: str
    request_id: str
    dry_run: bool
    output_preview: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class RunHistory:
    def __init__(self, *, max_records: int | None = None) -> None:
        if max_records is None:
            try:
                max_records = max(10, int(os.getenv("HAP_EXEC_HISTORY_MAX", "200")))
            except ValueError:
                max_records = 200
        self._items: deque[RunRecord] = deque(maxlen=max_records)

    def record(
        self,
        *,
        capability: str,
        args: dict[str, Any],
        ok: bool,
        duration_ms: int,
        detail: str,
        user_id: str,
        request_id: str,
        dry_run: bool,
        output_preview: str = "",
        extra: dict[str, Any] | None = None,
    ) -> RunRecord:
        rec = RunRecord(
            id=str(uuid.uuid4()),
            at=time.time(),
            capability=capability,
            args_summary=_summarise_args(args),
            ok=ok,
            duration_ms=duration_ms,
            detail=detail,
            user_id=user_id,
            request_id=request_id,
            dry_run=dry_run,
            output_preview=output_preview[:600],
            extra=dict(extra or {}),
        )
        self._items.append(rec)
        return rec

    def list(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return [r.as_dict() for r in list(self._items)[-limit:][::-1]]


def _summarise_args(args: dict[str, Any]) -> dict[str, Any]:
    """Trim long fields so the UI doesn't show 50KB blobs in the table."""
    out: dict[str, Any] = {}
    for k, v in (args or {}).items():
        if isinstance(v, str) and len(v) > 200:
            out[k] = v[:200] + "\u2026"
        elif isinstance(v, list) and len(v) > 12:
            out[k] = v[:12] + ["\u2026"]
        elif isinstance(v, dict):
            out[k] = {kk: ("..." if isinstance(vv, (dict, list)) else vv) for kk, vv in list(v.items())[:8]}
        else:
            out[k] = v
    return out


__all__ = ["RunHistory", "RunRecord"]
