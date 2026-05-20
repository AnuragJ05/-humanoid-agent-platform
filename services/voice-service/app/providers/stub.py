"""Hermetic stub providers — used in CI and when no creds are configured."""

from __future__ import annotations

from typing import Any, AsyncIterator, Awaitable, Callable

from app.audio import synth_silence


class StubSTTSession:
    async def start(
        self,
        *,
        language: str,
        sample_rate: int,
        on_partial: Callable[[str], Awaitable[None]],
        on_final: Callable[[str, float | None], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None:
        self._on_partial = on_partial
        self._on_final = on_final
        self._buffered = 0

    async def feed(self, pcm16: bytes) -> None:
        # Track buffered audio so flush() can emit something deterministic
        # for tests / smoke runs.
        self._buffered += len(pcm16)

    async def flush(self) -> None:
        if self._buffered > 0:
            await self._on_final("", None)
        self._buffered = 0

    async def close(self) -> None:
        return None


class StubSTT:
    name = "stub"

    def session(self) -> Any:
        return StubSTTSession()

    async def transcribe_one(self, audio_bytes: bytes, *, language: str = "en") -> str:
        return ""


class StubTTS:
    name = "stub"
    mime = "audio/pcm;rate=16000"
    sample_rate = 16_000

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
    ) -> AsyncIterator[bytes]:
        # ~80ms of silence per 12 chars so the avatar's lip-sync still has
        # something to schedule against in offline mode.
        if not text:
            return
        ms = max(120, int((len(text) / 12) * 80 / max(0.5, speed)))
        # Yield in 40ms slices so the client can start buffering.
        slice_ms = 40
        cursor = 0
        while cursor < ms:
            yield synth_silence(min(slice_ms, ms - cursor))
            cursor += slice_ms


__all__ = ["StubSTT", "StubSTTSession", "StubTTS"]
