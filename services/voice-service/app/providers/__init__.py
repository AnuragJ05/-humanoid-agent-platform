"""STT/TTS providers.

Each provider self-detects credentials and falls back to a stub when none
are present. Selection happens in `select_stt()` / `select_tts()` based on
`HAP_VOICE_STT` and `HAP_VOICE_TTS` env vars.
"""

from app.providers.base import (
    STTProvider,
    STTSession,
    TTSProvider,
    select_stt,
    select_tts,
)

__all__ = [
    "STTProvider",
    "STTSession",
    "TTSProvider",
    "select_stt",
    "select_tts",
]
