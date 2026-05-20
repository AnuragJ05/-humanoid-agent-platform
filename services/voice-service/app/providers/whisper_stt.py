"""faster-whisper STT.

Streaming behaviour:
- We accumulate PCM16 chunks into an in-memory buffer.
- On `flush()` (the client says "I'm done speaking") OR when the buffer
  exceeds `max_segment_seconds`, we transcribe the segment and emit a final.
- We do NOT emit partials per-chunk because Whisper isn't truly streaming;
  if you want word-level partials, wire up Deepgram or whisper-streaming.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Awaitable, Callable

from app.audio import wav_pcm16_header


class WhisperSTTSession:
    def __init__(self, model: object) -> None:
        self._model = model
        self._buffer = bytearray()
        self._on_partial: Callable[[str], Awaitable[None]] | None = None
        self._on_final: Callable[[str, float | None], Awaitable[None]] | None = None
        self._on_error: Callable[[str], Awaitable[None]] | None = None
        self._language = "en"
        self._sample_rate = 16_000
        self._max_seg_bytes = 16_000 * 2 * 12  # 12 s of mono PCM16
        self._busy = asyncio.Lock()

    async def start(
        self,
        *,
        language: str,
        sample_rate: int,
        on_partial: Callable[[str], Awaitable[None]],
        on_final: Callable[[str, float | None], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None:
        self._language = language
        self._sample_rate = sample_rate
        self._on_partial = on_partial
        self._on_final = on_final
        self._on_error = on_error

    async def feed(self, pcm16: bytes) -> None:
        if not pcm16:
            return
        self._buffer.extend(pcm16)
        if len(self._buffer) >= self._max_seg_bytes:
            await self._transcribe_buffer()

    async def flush(self) -> None:
        await self._transcribe_buffer()

    async def close(self) -> None:
        return None

    async def _transcribe_buffer(self) -> None:
        if not self._buffer or not self._on_final:
            return
        if self._busy.locked():
            return
        async with self._busy:
            data = bytes(self._buffer)
            self._buffer.clear()

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            num_samples = len(data) // 2
            f.write(wav_pcm16_header(num_samples, sample_rate=self._sample_rate))
            f.write(data)
            path = f.name

        try:
            result = await asyncio.to_thread(
                lambda: self._model.transcribe(  # type: ignore[union-attr]
                    path, language=self._language, vad_filter=True
                )
            )
            segments, info = result if isinstance(result, tuple) else (result, None)
            text = "".join(getattr(seg, "text", "") for seg in segments).strip()
            avg_conf = None
            try:
                if info is not None and hasattr(info, "language_probability"):
                    avg_conf = float(info.language_probability)
            except Exception:
                avg_conf = None
            if text:
                await self._on_final(text, avg_conf)
        except Exception as exc:
            if self._on_error:
                await self._on_error(f"whisper: {exc}")
        finally:
            Path(path).unlink(missing_ok=True)


class WhisperSTT:
    name = "whisper"

    def __init__(self, *, model_size: str = "tiny", device: str = "cpu") -> None:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]

        compute_type = "int8" if device == "cpu" else "float16"
        self._model = WhisperModel(model_size, device=device, compute_type=compute_type)

    def session(self) -> WhisperSTTSession:
        return WhisperSTTSession(self._model)

    async def transcribe_one(self, audio_bytes: bytes, *, language: str = "en") -> str:
        sess = self.session()
        captured: list[str] = []

        async def _on_final(text: str, _conf: float | None) -> None:
            captured.append(text)

        async def _noop(_text: str) -> None:
            return None

        async def _err(_msg: str) -> None:
            return None

        await sess.start(
            language=language, sample_rate=16_000,
            on_partial=_noop, on_final=_on_final, on_error=_err,
        )
        await sess.feed(audio_bytes)
        await sess.flush()
        await sess.close()
        return " ".join(captured).strip()


__all__ = ["WhisperSTT", "WhisperSTTSession"]
