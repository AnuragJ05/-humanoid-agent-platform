"""Provider protocols + selection.

A streaming-friendly STT exposes a per-connection session: feed it raw PCM16
chunks, get back partials + finals. Stateless single-shot transcribe is also
supported for older callers.

A streaming-friendly TTS yields audio chunks for a given utterance and a MIME
hint so the client knows how to play them.
"""

from __future__ import annotations

import os
from typing import AsyncIterator, Awaitable, Callable, Protocol


class STTSession(Protocol):
    """Per-WebSocket STT session.

    Implementations push partial/final messages by calling the supplied
    callbacks rather than returning them, so the provider can produce them
    asynchronously (Deepgram fires them from its own websocket, Whisper
    fires them after each VAD-bounded segment, etc).
    """

    async def start(
        self,
        *,
        language: str,
        sample_rate: int,
        on_partial: Callable[[str], Awaitable[None]],
        on_final: Callable[[str, float | None], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None: ...

    async def feed(self, pcm16: bytes) -> None: ...
    async def flush(self) -> None: ...
    async def close(self) -> None: ...


class STTProvider(Protocol):
    name: str

    def session(self) -> STTSession: ...

    async def transcribe_one(self, audio_bytes: bytes, *, language: str = "en") -> str:
        """Single-shot fallback for non-streaming callers."""
        ...


class TTSProvider(Protocol):
    name: str
    mime: str            # e.g. "audio/pcm;rate=16000" or "audio/mpeg"
    sample_rate: int | None

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
    ) -> AsyncIterator[bytes]: ...


# ── selection ─────────────────────────────────────────────────────────────
def select_stt() -> STTProvider:
    name = (os.getenv("HAP_VOICE_STT") or "auto").strip().lower()

    if name in {"deepgram", "auto"} and os.getenv("DEEPGRAM_API_KEY"):
        try:
            from app.providers.deepgram_stt import DeepgramSTT

            return DeepgramSTT()
        except Exception:
            if name == "deepgram":
                from app.providers.stub import StubSTT

                return StubSTT()

    if name in {"whisper", "auto"}:
        try:
            from app.providers.whisper_stt import WhisperSTT

            return WhisperSTT(
                model_size=os.getenv("HAP_WHISPER_MODEL", "tiny"),
                device=os.getenv("HAP_WHISPER_DEVICE", "cpu"),
            )
        except Exception:
            if name == "whisper":
                from app.providers.stub import StubSTT

                return StubSTT()

    from app.providers.stub import StubSTT

    return StubSTT()


def select_tts() -> TTSProvider:
    name = (os.getenv("HAP_VOICE_TTS") or "auto").strip().lower()

    if name in {"elevenlabs", "auto"} and os.getenv("ELEVENLABS_API_KEY"):
        try:
            from app.providers.elevenlabs_tts import ElevenLabsTTS

            return ElevenLabsTTS()
        except Exception:
            if name == "elevenlabs":
                from app.providers.stub import StubTTS

                return StubTTS()

    if name in {"coqui", "auto"} and os.getenv("COQUI_TTS_URL"):
        try:
            from app.providers.coqui_tts import CoquiTTS

            return CoquiTTS()
        except Exception:
            if name == "coqui":
                from app.providers.stub import StubTTS

                return StubTTS()

    from app.providers.stub import StubTTS

    return StubTTS()


__all__ = ["STTProvider", "STTSession", "TTSProvider", "select_stt", "select_tts"]
