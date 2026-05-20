"""Typed envelopes for the STT/TTS WebSocket protocols.

The wire format is JSON for control frames and raw binary for audio chunks.
Mixing is fine because Starlette's WebSocket exposes both `receive_text()`
and `receive_bytes()`. We keep envelopes Pydantic-typed so the FastAPI
docs page lists them and the unit tests can assert serialisation shape.
"""

from __future__ import annotations

import base64
from typing import Any, Literal

from pydantic import BaseModel, Field


# ── STT (client -> server) ─────────────────────────────────────────────────
class SttHello(BaseModel):
    type: Literal["hello"] = "hello"
    sample_rate: int = 16_000
    encoding: Literal["pcm16"] = "pcm16"
    language: str = "en"


class SttFlush(BaseModel):
    """Tell the provider to finalise the current segment and emit the final."""
    type: Literal["flush"] = "flush"


class SttClose(BaseModel):
    type: Literal["close"] = "close"


# ── STT (server -> client) ─────────────────────────────────────────────────
class SttReady(BaseModel):
    type: Literal["ready"] = "ready"
    provider: str
    sample_rate: int
    encoding: str
    wake_words: list[str]
    barge_in: bool


class SttPartial(BaseModel):
    type: Literal["partial"] = "partial"
    text: str


class SttFinal(BaseModel):
    type: Literal["final"] = "final"
    text: str
    confidence: float | None = None
    duration_ms: int | None = None


class SttVad(BaseModel):
    type: Literal["vad"] = "vad"
    speaking: bool


class SttWake(BaseModel):
    type: Literal["wake.detected"] = "wake.detected"
    phrase: str


class SttError(BaseModel):
    type: Literal["error"] = "error"
    detail: str


class SttEnd(BaseModel):
    type: Literal["end"] = "end"


# ── TTS (client -> server) ─────────────────────────────────────────────────
class TtsSpeak(BaseModel):
    type: Literal["speak"] = "speak"
    text: str
    voice: str | None = None
    speed: float = 1.0
    request_id: str | None = None


class TtsCancel(BaseModel):
    type: Literal["cancel"] = "cancel"
    request_id: str | None = None


# ── TTS (server -> client) ─────────────────────────────────────────────────
class TtsReady(BaseModel):
    type: Literal["ready"] = "ready"
    provider: str
    mime: str
    sample_rate: int | None = None


class TtsChunk(BaseModel):
    """Inline base64 audio chunk. We also send raw binary frames; this is the
    JSON-only fallback for clients that prefer text frames."""
    type: Literal["chunk"] = "chunk"
    audio_b64: str
    seq: int
    request_id: str | None = None


class TtsEnd(BaseModel):
    type: Literal["end"] = "end"
    request_id: str | None = None


class TtsError(BaseModel):
    type: Literal["error"] = "error"
    detail: str
    request_id: str | None = None


# ── helpers ────────────────────────────────────────────────────────────────
def envelope(payload: BaseModel) -> str:
    return payload.model_dump_json()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def from_b64(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"))


def parse_stt_client(data: dict[str, Any]) -> BaseModel:
    """Dispatch an inbound STT control frame to the right model."""
    t = data.get("type")
    if t == "hello":  return SttHello.model_validate(data)
    if t == "flush":  return SttFlush.model_validate(data)
    if t == "close":  return SttClose.model_validate(data)
    raise ValueError(f"unknown STT client frame: {t!r}")


def parse_tts_client(data: dict[str, Any]) -> BaseModel:
    t = data.get("type")
    if t == "speak":  return TtsSpeak.model_validate(data)
    if t == "cancel": return TtsCancel.model_validate(data)
    raise ValueError(f"unknown TTS client frame: {t!r}")


__all__ = [
    "SttHello", "SttFlush", "SttClose",
    "SttReady", "SttPartial", "SttFinal", "SttVad", "SttWake", "SttError", "SttEnd",
    "TtsSpeak", "TtsCancel",
    "TtsReady", "TtsChunk", "TtsEnd", "TtsError",
    "b64", "envelope", "from_b64",
    "parse_stt_client", "parse_tts_client",
]
