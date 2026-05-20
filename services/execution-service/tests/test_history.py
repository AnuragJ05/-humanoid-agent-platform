"""Recent-runs ring buffer."""

from __future__ import annotations

from app.history import RunHistory


def test_records_in_newest_first_order():
    h = RunHistory(max_records=10)
    for i in range(5):
        h.record(
            capability="execution:shell.run",
            args={"command": f"echo {i}"},
            ok=True, duration_ms=10, detail="ok",
            user_id="u", request_id=f"r{i}", dry_run=False,
            output_preview=f"{i}",
        )
    out = h.list()
    assert [r["request_id"] for r in out] == [f"r{i}" for i in range(4, -1, -1)]


def test_ring_buffer_evicts_oldest():
    h = RunHistory(max_records=3)
    for i in range(5):
        h.record(
            capability="x", args={}, ok=True, duration_ms=0, detail="",
            user_id="u", request_id=f"r{i}", dry_run=False,
        )
    out = h.list()
    assert len(out) == 3
    assert [r["request_id"] for r in out] == ["r4", "r3", "r2"]


def test_args_summary_truncates_long_strings():
    h = RunHistory(max_records=2)
    big = "x" * 1000
    rec = h.record(
        capability="x", args={"command": big}, ok=True, duration_ms=0, detail="",
        user_id="u", request_id="r", dry_run=False,
    )
    assert len(rec.args_summary["command"]) <= 201  # 200 chars + ellipsis


def test_args_summary_truncates_long_lists():
    h = RunHistory(max_records=2)
    rec = h.record(
        capability="x", args={"items": list(range(100))}, ok=True, duration_ms=0, detail="",
        user_id="u", request_id="r", dry_run=False,
    )
    assert len(rec.args_summary["items"]) <= 13  # 12 items + ellipsis


def test_output_preview_clamped():
    h = RunHistory(max_records=1)
    rec = h.record(
        capability="x", args={}, ok=True, duration_ms=0, detail="",
        user_id="u", request_id="r", dry_run=False,
        output_preview="y" * 5000,
    )
    assert len(rec.output_preview) <= 600
