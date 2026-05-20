"""Wire-format invariants for the STT/TTS WebSocket envelopes."""

from __future__ import annotations

import json

import pytest

from app.protocol import (
    SttClose,
    SttFinal,
    SttHello,
    SttPartial,
    SttReady,
    SttWake,
    TtsCancel,
    TtsChunk,
    TtsReady,
    TtsSpeak,
    b64,
    envelope,
    from_b64,
    parse_stt_client,
    parse_tts_client,
)


def test_envelope_is_compact_json_with_type():
    s = envelope(SttPartial(text="hello"))
    assert json.loads(s) == {"type": "partial", "text": "hello"}


def test_b64_roundtrip():
    data = b"\x00\x01\x02\x03\xfe\xff"
    assert from_b64(b64(data)) == data


def test_parse_stt_client_dispatches_by_type():
    hello = parse_stt_client({"type": "hello", "sample_rate": 16000})
    assert isinstance(hello, SttHello)
    assert hello.sample_rate == 16000

    close = parse_stt_client({"type": "close"})
    assert isinstance(close, SttClose)


def test_parse_stt_client_rejects_unknown_type():
    with pytest.raises(ValueError):
        parse_stt_client({"type": "nope"})


def test_parse_tts_client_dispatches_by_type():
    speak = parse_tts_client({"type": "speak", "text": "hi"})
    assert isinstance(speak, TtsSpeak)
    assert speak.text == "hi"
    cancel = parse_tts_client({"type": "cancel"})
    assert isinstance(cancel, TtsCancel)


def test_stt_ready_payload_carries_capabilities():
    s = envelope(SttReady(
        provider="whisper", sample_rate=16000, encoding="pcm16",
        wake_words=["hey hap"], barge_in=True,
    ))
    obj = json.loads(s)
    assert obj["wake_words"] == ["hey hap"]
    assert obj["barge_in"] is True


def test_tts_chunk_serialises_b64_audio():
    s = envelope(TtsChunk(audio_b64=b64(b"abcd"), seq=0))
    assert json.loads(s)["audio_b64"] == "YWJjZA=="


def test_tts_ready_carries_mime():
    s = envelope(TtsReady(provider="elevenlabs", mime="audio/mpeg", sample_rate=None))
    obj = json.loads(s)
    assert obj["mime"] == "audio/mpeg"
    assert obj["sample_rate"] is None


def test_stt_final_optional_confidence():
    s = envelope(SttFinal(text="hello", confidence=0.93, duration_ms=820))
    obj = json.loads(s)
    assert obj["confidence"] == 0.93
    assert obj["duration_ms"] == 820


def test_stt_wake_envelope():
    obj = json.loads(envelope(SttWake(phrase="hey hap")))
    assert obj == {"type": "wake.detected", "phrase": "hey hap"}
