"""Audio helpers — PCM16 canonicalisation + energy-based VAD.

The frontend sends little-endian signed 16-bit PCM at a single configured
sample rate (default 16 kHz mono). Providers want different formats:

- Whisper:    16 kHz mono PCM16 or float32
- Deepgram:   16 kHz mono PCM16 (raw)
- ElevenLabs TTS: returns mp3 / pcm_16000 / opus chunks (passthrough)
- Coqui TTS:  returns wav (we strip the header before re-emitting)

Keeping the canonical form as PCM16 mono lets the providers stay simple.

The VAD here is intentionally tiny — root-mean-square energy with
hysteresis. Real prod runs will plug in Silero or webrtcvad, but this gets
the barge-in path moving without extra deps.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Iterable

DEFAULT_SAMPLE_RATE = 16_000
BYTES_PER_SAMPLE = 2  # PCM16


@dataclass(slots=True)
class VADState:
    """Hysteretic energy-based VAD state.

    Crosses into 'speaking' when RMS exceeds `enter` for `enter_ms` of audio,
    and back to 'silent' when RMS stays under `exit` for `exit_ms`. The two
    thresholds prevent rapid flip-flop on borderline signals.
    """

    enter: float = 0.012     # ~ -38 dBFS
    exit: float = 0.006      # ~ -44 dBFS
    enter_ms: int = 80
    exit_ms: int = 320

    speaking: bool = False
    above_ms: float = 0.0
    below_ms: float = 0.0


def rms_pcm16(buf: bytes) -> float:
    """Root-mean-square amplitude in [0..1] of a PCM16 little-endian buffer."""
    n = len(buf) // BYTES_PER_SAMPLE
    if n == 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", buf[: n * BYTES_PER_SAMPLE])
    acc = 0.0
    for s in samples:
        acc += (s / 32768.0) ** 2
    return math.sqrt(acc / n)


def update_vad(
    state: VADState,
    buf: bytes,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
) -> tuple[bool, bool]:
    """Feed a chunk of PCM16 into the VAD.

    Returns `(currently_speaking, transition_event)` where
    `transition_event` is True iff this chunk changed the speaking state.
    """
    if not buf:
        return state.speaking, False
    duration_ms = (len(buf) / BYTES_PER_SAMPLE) * 1000.0 / sample_rate
    energy = rms_pcm16(buf)

    transitioned = False
    if energy >= state.enter:
        state.above_ms += duration_ms
        state.below_ms = 0.0
        if not state.speaking and state.above_ms >= state.enter_ms:
            state.speaking = True
            transitioned = True
    elif energy < state.exit:
        state.below_ms += duration_ms
        state.above_ms = 0.0
        if state.speaking and state.below_ms >= state.exit_ms:
            state.speaking = False
            transitioned = True
    else:
        # Mid-zone: drift counters slowly toward zero so we don't accumulate
        # forever on borderline-quiet signals.
        state.above_ms = max(0.0, state.above_ms - duration_ms * 0.5)
        state.below_ms = max(0.0, state.below_ms - duration_ms * 0.5)

    return state.speaking, transitioned


def is_silence(buf: bytes, *, threshold: float = 0.005) -> bool:
    """Coarser silence check — used to gate trivial transcribe() calls."""
    return rms_pcm16(buf) < threshold


def chunks(buf: bytes, n: int) -> Iterable[bytes]:
    for i in range(0, len(buf), n):
        yield buf[i : i + n]


def wav_pcm16_header(num_samples: int, *, sample_rate: int = DEFAULT_SAMPLE_RATE,
                     channels: int = 1) -> bytes:
    """Generate a WAV (RIFF) header for `num_samples` mono PCM16 samples."""
    byte_rate = sample_rate * channels * BYTES_PER_SAMPLE
    block_align = channels * BYTES_PER_SAMPLE
    data_size = num_samples * BYTES_PER_SAMPLE * channels
    return (
        b"RIFF"
        + struct.pack("<I", 36 + data_size)
        + b"WAVE"
        + b"fmt "
        + struct.pack("<IHHIIHH", 16, 1, channels, sample_rate, byte_rate, block_align, 16)
        + b"data"
        + struct.pack("<I", data_size)
    )


def synth_silence(duration_ms: int, *, sample_rate: int = DEFAULT_SAMPLE_RATE) -> bytes:
    """Generate silent PCM16 — used by the stub TTS provider for offline demos."""
    n = int(sample_rate * duration_ms / 1000)
    return b"\x00\x00" * n


def synth_sine_pcm16(
    freq_hz: float,
    duration_ms: int,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    amplitude: float = 0.2,
) -> bytes:
    """Generate a pure-tone PCM16 buffer. Useful for browser playback tests."""
    n = int(sample_rate * duration_ms / 1000)
    out = bytearray(n * BYTES_PER_SAMPLE)
    amp = max(0.0, min(amplitude, 1.0)) * 32767.0
    two_pi_f_over_sr = 2 * math.pi * freq_hz / sample_rate
    for i in range(n):
        v = int(amp * math.sin(two_pi_f_over_sr * i))
        struct.pack_into("<h", out, i * BYTES_PER_SAMPLE, v)
    return bytes(out)


__all__ = [
    "BYTES_PER_SAMPLE",
    "DEFAULT_SAMPLE_RATE",
    "VADState",
    "chunks",
    "is_silence",
    "rms_pcm16",
    "synth_silence",
    "synth_sine_pcm16",
    "update_vad",
    "wav_pcm16_header",
]
