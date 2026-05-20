"""Coqui TTS — proxy to a local Coqui server (or compatible /api/tts endpoint).

Runs the synthesis on a sidecar (`coqui-tts` Docker image) and streams the
resulting WAV bytes to the client. The first 44 bytes of WAV are the RIFF
header — we forward them so the browser can decode using `decodeAudioData`.

Env:
    COQUI_TTS_URL    base URL, e.g. http://coqui:5002
    COQUI_TTS_VOICE  optional voice id passed as `?speaker_id=`
"""

from __future__ import annotations

import os
from typing import AsyncIterator

import httpx


class CoquiTTS:
    name = "coqui"
    mime = "audio/wav"
    sample_rate = 22_050  # default Coqui rate; clients decode WAV anyway

    def __init__(self) -> None:
        base = os.getenv("COQUI_TTS_URL")
        if not base:
            raise RuntimeError("COQUI_TTS_URL is required for CoquiTTS")
        self._base = base.rstrip("/")
        self._voice = os.getenv("COQUI_TTS_VOICE")
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=None))

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
    ) -> AsyncIterator[bytes]:
        if not text.strip():
            return
        params: dict[str, str] = {"text": text}
        v = voice or self._voice
        if v:
            params["speaker_id"] = v
        async with self._http.stream("GET", f"{self._base}/api/tts", params=params) as resp:
            if resp.status_code != 200:
                detail = (await resp.aread())[:200].decode("utf-8", errors="replace")
                raise RuntimeError(f"coqui HTTP {resp.status_code}: {detail}")
            async for chunk in resp.aiter_bytes(chunk_size=4096):
                if chunk:
                    yield chunk


__all__ = ["CoquiTTS"]
