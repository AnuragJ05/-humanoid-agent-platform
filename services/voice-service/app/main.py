"""Voice Service — STT/TTS streaming with wake-word + barge-in.

Two WebSocket endpoints:

/ws/stt  — Client streams PCM16 mono audio (binary frames). Server emits
           JSON: ready -> partial* -> final -> [vad, wake.detected]* -> end.
           Control frames: hello (sample rate / lang), flush, close.

/ws/tts  — Client sends JSON `{type:"speak", text, voice?}`. Server emits a
           `ready` frame with mime, then a stream of binary audio chunks
           interleaved with `chunk` JSON envelopes (for clients that prefer
           text), terminated by `end`. `cancel` aborts mid-utterance —
           used by the frontend's barge-in path.

Auth: handled at the api-gateway WS bridge; this service trusts the
internal token on the upgrade request (same pattern as HTTP).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from typing import Annotated, Any

from fastapi import Depends, WebSocket, WebSocketDisconnect

from hap_shared.fastapi import create_app, get_principal
from hap_shared.logging import get_logger
from hap_shared.security.principal import Principal

from app.audio import DEFAULT_SAMPLE_RATE, VADState, update_vad
from app.protocol import (
    SttEnd,
    SttError,
    SttFinal,
    SttPartial,
    SttReady,
    SttVad,
    SttWake,
    TtsChunk,
    TtsEnd,
    TtsError,
    TtsReady,
    b64,
    envelope,
    parse_stt_client,
    parse_tts_client,
)
from app.providers import select_stt, select_tts
from app.wake_word import WakeWordDetector, from_env as wake_from_env

_log = get_logger("hap.voice")

app = create_app(
    service_name="voice-service",
    version="0.2.0",
    description="Streaming STT/TTS with wake-word + barge-in.",
)

_stt = select_stt()
_tts = select_tts()
_wake = wake_from_env()
_BARGE_IN = os.getenv("HAP_VOICE_BARGE_IN", "1").lower() not in {"0", "false", "no"}


@app.get("/voice/info")
async def voice_info(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    return {
        "stt": {"name": getattr(_stt, "name", "unknown")},
        "tts": {
            "name": getattr(_tts, "name", "unknown"),
            "mime": getattr(_tts, "mime", "application/octet-stream"),
            "sample_rate": getattr(_tts, "sample_rate", None),
        },
        "wake_words": list(_wake.phrases),
        "wake_enabled": _wake.enabled,
        "barge_in": _BARGE_IN,
        "sample_rate": DEFAULT_SAMPLE_RATE,
        "user": principal.user_id,
    }


@app.get("/voice/health")
async def voice_health(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, str]:
    return {"status": "ok", "user": principal.user_id}


# ── STT WebSocket ──────────────────────────────────────────────────────────
@app.websocket("/ws/stt")
async def ws_stt(websocket: WebSocket) -> None:
    await websocket.accept()
    sample_rate = DEFAULT_SAMPLE_RATE
    language = "en"

    # Drain an optional `hello` control frame (best effort; falls back to defaults).
    try:
        first = await asyncio.wait_for(websocket.receive(), timeout=0.5)
        if "text" in first and first["text"]:
            try:
                msg = parse_stt_client(json.loads(first["text"]))
                if msg.__class__.__name__ == "SttHello":
                    sample_rate = getattr(msg, "sample_rate", sample_rate)
                    language = getattr(msg, "language", language)
            except Exception:
                pass
        elif "bytes" in first and first["bytes"]:
            # First frame was already audio — we'll feed it after start.
            audio_first: bytes | None = first["bytes"]
        else:
            audio_first = None
    except asyncio.TimeoutError:
        audio_first = None
    except Exception:
        audio_first = None
    else:
        audio_first = first.get("bytes") if "bytes" in first else None

    await websocket.send_text(envelope(SttReady(
        provider=getattr(_stt, "name", "unknown"),
        sample_rate=sample_rate,
        encoding="pcm16",
        wake_words=list(_wake.phrases),
        barge_in=_BARGE_IN,
    )))

    session = _stt.session()
    vad = VADState()

    async def on_partial(text: str) -> None:
        await websocket.send_text(envelope(SttPartial(text=text)))
        phrase = _wake.matches(text)
        if phrase:
            await websocket.send_text(envelope(SttWake(phrase=phrase)))

    async def on_final(text: str, conf: float | None) -> None:
        await websocket.send_text(envelope(SttFinal(text=text, confidence=conf)))
        phrase = _wake.matches(text)
        if phrase:
            await websocket.send_text(envelope(SttWake(phrase=phrase)))

    async def on_error(detail: str) -> None:
        with contextlib.suppress(Exception):
            await websocket.send_text(envelope(SttError(detail=detail)))

    try:
        await session.start(
            language=language,
            sample_rate=sample_rate,
            on_partial=on_partial,
            on_final=on_final,
            on_error=on_error,
        )
    except Exception as exc:
        _log.warning("voice.stt.start_failed", error=str(exc))
        await on_error(f"start failed: {exc}")
        await websocket.close()
        return

    try:
        if audio_first:
            await _ingest_audio_chunk(session, vad, sample_rate, audio_first, websocket)

        while True:
            frame = await websocket.receive()
            if frame.get("type") == "websocket.disconnect":
                break
            if "bytes" in frame and frame["bytes"]:
                await _ingest_audio_chunk(session, vad, sample_rate, frame["bytes"], websocket)
            elif "text" in frame and frame["text"]:
                try:
                    ctrl = parse_stt_client(json.loads(frame["text"]))
                except Exception as exc:
                    await on_error(f"bad control frame: {exc}")
                    continue
                cls = ctrl.__class__.__name__
                if cls == "SttFlush":
                    await session.flush()
                elif cls == "SttClose":
                    break
    except WebSocketDisconnect:
        pass
    finally:
        with contextlib.suppress(Exception):
            await session.flush()
        with contextlib.suppress(Exception):
            await session.close()
        with contextlib.suppress(Exception):
            await websocket.send_text(envelope(SttEnd()))


async def _ingest_audio_chunk(
    session: Any,
    vad: VADState,
    sample_rate: int,
    chunk: bytes,
    websocket: WebSocket,
) -> None:
    speaking, transitioned = update_vad(vad, chunk, sample_rate=sample_rate)
    if transitioned:
        await websocket.send_text(envelope(SttVad(speaking=speaking)))
    await session.feed(chunk)


# ── TTS WebSocket ──────────────────────────────────────────────────────────
@app.websocket("/ws/tts")
async def ws_tts(websocket: WebSocket) -> None:
    await websocket.accept()
    await websocket.send_text(envelope(TtsReady(
        provider=getattr(_tts, "name", "unknown"),
        mime=getattr(_tts, "mime", "application/octet-stream"),
        sample_rate=getattr(_tts, "sample_rate", None),
    )))

    current: asyncio.Task[None] | None = None

    async def synth_to_client(text: str, voice: str | None, speed: float, request_id: str | None) -> None:
        seq = 0
        try:
            async for chunk in _tts.synthesize(text, voice=voice, speed=speed):
                if not chunk:
                    continue
                # Send raw binary for low-overhead streaming, plus a JSON
                # envelope for the meta (some clients only listen for JSON).
                await websocket.send_bytes(chunk)
                await websocket.send_text(envelope(
                    TtsChunk(audio_b64=b64(chunk), seq=seq, request_id=request_id)
                ))
                seq += 1
            await websocket.send_text(envelope(TtsEnd(request_id=request_id)))
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await websocket.send_text(envelope(TtsEnd(request_id=request_id)))
            raise
        except Exception as exc:
            with contextlib.suppress(Exception):
                await websocket.send_text(envelope(TtsError(detail=str(exc), request_id=request_id)))

    try:
        while True:
            frame = await websocket.receive()
            if frame.get("type") == "websocket.disconnect":
                break
            if "text" not in frame or not frame["text"]:
                continue
            try:
                ctrl = parse_tts_client(json.loads(frame["text"]))
            except Exception as exc:
                await websocket.send_text(envelope(TtsError(detail=f"bad frame: {exc}")))
                continue
            cls = ctrl.__class__.__name__
            if cls == "TtsSpeak":
                # Cancel any in-flight synthesis (barge-in or rapid follow-up).
                if current and not current.done():
                    current.cancel()
                    with contextlib.suppress(BaseException):
                        await current
                current = asyncio.create_task(
                    synth_to_client(
                        text=getattr(ctrl, "text", ""),
                        voice=getattr(ctrl, "voice", None),
                        speed=float(getattr(ctrl, "speed", 1.0)),
                        request_id=getattr(ctrl, "request_id", None),
                    )
                )
            elif cls == "TtsCancel":
                if current and not current.done():
                    current.cancel()
                    with contextlib.suppress(BaseException):
                        await current
                    current = None
    except WebSocketDisconnect:
        pass
    finally:
        if current and not current.done():
            current.cancel()
            with contextlib.suppress(BaseException):
                await current
