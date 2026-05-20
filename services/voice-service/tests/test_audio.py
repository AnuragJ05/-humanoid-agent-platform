"""PCM16 utilities, energy detection, hysteretic VAD."""

from __future__ import annotations

import struct

import pytest

from app.audio import (
    BYTES_PER_SAMPLE,
    DEFAULT_SAMPLE_RATE,
    VADState,
    is_silence,
    rms_pcm16,
    synth_silence,
    synth_sine_pcm16,
    update_vad,
    wav_pcm16_header,
)


def test_silence_buffer_has_zero_rms():
    buf = synth_silence(100)  # 100 ms of silence
    assert rms_pcm16(buf) == 0.0
    assert is_silence(buf)


def test_sine_buffer_has_expected_rms():
    # 0.2 amplitude sine -> RMS ~ 0.1414 (amplitude / sqrt(2))
    buf = synth_sine_pcm16(440, 200, amplitude=0.2)
    rms = rms_pcm16(buf)
    assert rms == pytest.approx(0.1414, abs=0.01)
    assert not is_silence(buf)


def test_rms_handles_short_buffers():
    assert rms_pcm16(b"") == 0.0
    # one sample only
    one = struct.pack("<h", 16384)  # 0.5 amplitude
    assert rms_pcm16(one) == pytest.approx(0.5, abs=1e-3)


def test_vad_does_not_trigger_on_quiet_audio():
    state = VADState()
    quiet = synth_sine_pcm16(440, 200, amplitude=0.001)
    speaking, transitioned = update_vad(state, quiet)
    assert not speaking
    assert not transitioned


def test_vad_triggers_after_enter_window():
    state = VADState(enter=0.05, exit=0.02, enter_ms=80, exit_ms=200)
    loud = synth_sine_pcm16(440, 100, amplitude=0.8)  # ~565 ms is too short — use 100ms x N

    # First 100ms of loud audio should not yet flip the state (need 80ms above + headroom).
    # Feed three 50ms loud chunks; the second crosses the 80ms threshold.
    chunk = synth_sine_pcm16(440, 50, amplitude=0.8)
    speaking, transitioned = update_vad(state, chunk)
    assert speaking is False
    assert transitioned is False
    speaking, transitioned = update_vad(state, chunk)
    assert speaking is True
    assert transitioned is True


def test_vad_returns_to_silence_after_exit_window():
    state = VADState(enter=0.05, exit=0.02, enter_ms=20, exit_ms=80)
    # Get into speaking state.
    loud = synth_sine_pcm16(440, 30, amplitude=0.8)
    update_vad(state, loud)
    update_vad(state, loud)
    assert state.speaking is True

    # Now feed silence. exit_ms=80 → need at least two 50ms silent chunks.
    quiet = synth_silence(50)
    speaking, transitioned = update_vad(state, quiet)
    assert speaking is True
    assert transitioned is False
    speaking, transitioned = update_vad(state, quiet)
    assert speaking is False
    assert transitioned is True


def test_vad_ignores_empty_chunks():
    state = VADState()
    speaking, transitioned = update_vad(state, b"")
    assert not transitioned
    assert speaking is False


def test_wav_header_size_matches_samples():
    n = 16_000  # 1 second at 16kHz
    h = wav_pcm16_header(n, sample_rate=16_000)
    # RIFF + size(4) + WAVE + fmt block (8 + 16) + data block (4 + 4) = 44 bytes
    assert len(h) == 44
    # data size field in the header equals samples * 2.
    data_size = struct.unpack("<I", h[40:44])[0]
    assert data_size == n * BYTES_PER_SAMPLE


def test_synth_silence_length_matches_duration():
    buf = synth_silence(250)  # 250 ms
    expected_samples = DEFAULT_SAMPLE_RATE // 4
    assert len(buf) == expected_samples * BYTES_PER_SAMPLE
