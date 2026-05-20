"""ElevenLabs streaming TTS.

Uses the HTTP streaming endpoint (more compatible than the WS endpoint and
cheaper). Returns audio chunks as soon as they arrive.

Env:
    ELEVENLABS_API_KEY        required
    ELEVENLABS_VOICE_ID       voice id (default Rachel: "21m00Tcm4TlvDq8ikWAM")
    ELEVENLABS_MODEL_ID       model (default "eleven_turbo_v2_5")
    ELEVENLABS_OUTPUT_FORMAT  default "mp3_44100_128"
"""

from __future__ import annotations

import os
from typing import AsyncIterator

import httpx


_BASE = "https://api.elevenlabs.io/v1/text-to-speech"


class ElevenLabsTTS:
    name = "elevenlabs"
    sample_rate = None  # mp3 by default; clients decode

    def __init__(self) -> None:
        api_key = os.getenv("ELEVENLABS_API_KEY")
        if not api_key:
            raise RuntimeError("ELEVENLABS_API_KEY is required for ElevenLabsTTS")
        self._api_key = api_key
        self._voice_id = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
        self._model_id = os.getenv("ELEVENLABS_MODEL_ID", "eleven_turbo_v2_5")
        self._output_format = os.getenv("ELEVENLABS_OUTPUT_FORMAT", "mp3_44100_128")
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=None))
        self.mime = _mime_for(self._output_format)

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
    ) -> AsyncIterator[bytes]:
        if not text.strip():
            return
        voice_id = voice or self._voice_id
        url = f"{_BASE}/{voice_id}/stream"
        params = {"output_format": self._output_format}
        body = {
            "text": text,
            "model_id": self._model_id,
            "voice_settings": {
                "stability": 0.45,
                "similarity_boost": 0.85,
                "style": 0.2,
                "use_speaker_boost": True,
                "speed": max(0.5, min(speed, 1.5)),
            },
        }
        headers = {
            "xi-api-key": self._api_key,
            "accept": self.mime,
            "content-type": "application/json",
        }
        async with self._http.stream(
            "POST", url, params=params, json=body, headers=headers
        ) as resp:
            if resp.status_code != 200:
                # Drain to a brief error payload and abort the stream.
                detail = (await resp.aread())[:200].decode("utf-8", errors="replace")
                raise RuntimeError(f"elevenlabs HTTP {resp.status_code}: {detail}")
            async for chunk in resp.aiter_bytes(chunk_size=4096):
                if chunk:
                    yield chunk


def _mime_for(fmt: str) -> str:
    fmt = fmt.lower()
    if fmt.startswith("mp3"):
        return "audio/mpeg"
    if fmt.startswith("pcm"):
        # pcm_16000 -> audio/pcm;rate=16000
        rate = "".join(c for c in fmt[4:] if c.isdigit()) or "16000"
        return f"audio/pcm;rate={rate}"
    if fmt.startswith("opus"):
        return "audio/ogg;codecs=opus"
    if fmt.startswith("wav") or fmt.startswith("ulaw"):
        return "audio/wav"
    return "application/octet-stream"


__all__ = ["ElevenLabsTTS"]
