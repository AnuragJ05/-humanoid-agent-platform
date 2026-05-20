"""Deepgram live streaming STT.

Holds an outbound websocket to Deepgram per-session, forwards PCM16 chunks
upstream, and parses inbound JSON to emit partial / final transcripts back
to the caller via the supplied callbacks.

Auth via `DEEPGRAM_API_KEY`. Model + tier overridable via env.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Awaitable, Callable
from urllib.parse import urlencode


_DEEPGRAM_LIVE_URL = "wss://api.deepgram.com/v1/listen"


class DeepgramSTTSession:
    def __init__(self, *, api_key: str, model: str, tier: str) -> None:
        self._api_key = api_key
        self._model = model
        self._tier = tier
        self._ws = None
        self._reader_task: asyncio.Task[None] | None = None
        self._on_partial: Callable[[str], Awaitable[None]] | None = None
        self._on_final: Callable[[str, float | None], Awaitable[None]] | None = None
        self._on_error: Callable[[str], Awaitable[None]] | None = None
        self._closed = False

    async def start(
        self,
        *,
        language: str,
        sample_rate: int,
        on_partial: Callable[[str], Awaitable[None]],
        on_final: Callable[[str, float | None], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None:
        import websockets  # type: ignore[import-not-found]

        self._on_partial = on_partial
        self._on_final = on_final
        self._on_error = on_error

        params = {
            "encoding": "linear16",
            "sample_rate": str(sample_rate),
            "channels": "1",
            "model": self._model,
            "tier": self._tier,
            "language": language,
            "interim_results": "true",
            "smart_format": "true",
            "punctuate": "true",
        }
        url = f"{_DEEPGRAM_LIVE_URL}?{urlencode(params)}"
        self._ws = await websockets.connect(
            url,
            additional_headers={"Authorization": f"Token {self._api_key}"},
            max_size=2 ** 23,
        )
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        assert self._ws is not None
        try:
            async for raw in self._ws:
                if isinstance(raw, bytes):
                    continue
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                channel = (msg.get("channel") or {}).get("alternatives") or []
                if not channel:
                    continue
                alt = channel[0]
                text = (alt.get("transcript") or "").strip()
                if not text:
                    continue
                conf = alt.get("confidence")
                is_final = bool(msg.get("is_final"))
                if is_final and self._on_final:
                    await self._on_final(text, float(conf) if conf is not None else None)
                elif not is_final and self._on_partial:
                    await self._on_partial(text)
        except Exception as exc:
            if self._on_error and not self._closed:
                await self._on_error(f"deepgram: {exc}")

    async def feed(self, pcm16: bytes) -> None:
        if not self._ws or not pcm16:
            return
        try:
            await self._ws.send(pcm16)
        except Exception as exc:
            if self._on_error:
                await self._on_error(f"deepgram.send: {exc}")

    async def flush(self) -> None:
        # Deepgram finalises segments based on its own VAD; nothing to do.
        return None

    async def close(self) -> None:
        self._closed = True
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
        if self._reader_task:
            self._reader_task.cancel()


class DeepgramSTT:
    name = "deepgram"

    def __init__(self) -> None:
        api_key = os.getenv("DEEPGRAM_API_KEY")
        if not api_key:
            raise RuntimeError("DEEPGRAM_API_KEY is required for DeepgramSTT")
        self._api_key = api_key
        self._model = os.getenv("DEEPGRAM_MODEL", "nova-2")
        self._tier = os.getenv("DEEPGRAM_TIER", "enhanced")

    def session(self) -> DeepgramSTTSession:
        return DeepgramSTTSession(
            api_key=self._api_key, model=self._model, tier=self._tier,
        )

    async def transcribe_one(self, audio_bytes: bytes, *, language: str = "en") -> str:
        # For one-shot we stream the whole buffer through a transient session.
        captured: list[str] = []

        async def _on_final(text: str, _conf: float | None) -> None:
            captured.append(text)

        async def _noop(_text: str) -> None:
            return None

        async def _err(_msg: str) -> None:
            return None

        sess = self.session()
        await sess.start(
            language=language, sample_rate=16_000,
            on_partial=_noop, on_final=_on_final, on_error=_err,
        )
        try:
            await sess.feed(audio_bytes)
            # Give Deepgram a moment to finalise; bounded so unit tests are fast.
            await asyncio.sleep(0.2)
        finally:
            await sess.close()
        return " ".join(captured).strip()


__all__ = ["DeepgramSTT", "DeepgramSTTSession"]
