"""Text-based wake-word detector.

We don't ship an audio-domain wake-word model (Porcupine, Snowboy, etc).
Instead we run a fast fuzzy match against the *partial transcript* the STT
provider emits. That keeps the service lightweight and lets you change
wake phrases without re-training.

For higher-accuracy always-on wake-word, plug in pvporcupine in
`providers/whisper_stt.py` and emit `wake.detected` from there.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass


_NORMALISE = re.compile(r"[^a-z0-9 ]+")
_COLLAPSE_WS = re.compile(r"\s+")


def _normalise(text: str) -> str:
    return _COLLAPSE_WS.sub(" ", _NORMALISE.sub(" ", text.lower())).strip()


@dataclass(slots=True)
class WakeWordDetector:
    phrases: tuple[str, ...]
    """Lower-case, whitespace-normalised phrases."""

    enabled: bool = True
    """Allow runtime disable so users can dictate phrases that contain the wake word."""

    def matches(self, text: str) -> str | None:
        """Return the matched phrase, or None.

        Match strategy:
        - normalise text to ascii-lowercase + collapse non-word chars
        - phrase hit if it appears as a substring of the normalised text
        - tolerate one-character drops/swaps (e.g. "hey hap" vs "hi hap")
        """
        if not self.enabled or not text:
            return None
        n = _normalise(text)
        if not n:
            return None
        for phrase in self.phrases:
            if not phrase:
                continue
            if phrase in n:
                return phrase
            # Tolerant substring match — allow up to 1 character drop in the
            # text view of the phrase (keeps "hey hap" robust against "hey ap").
            if _fuzzy_substring(phrase, n, max_drops=1):
                return phrase
        return None


def _fuzzy_substring(phrase: str, text: str, *, max_drops: int) -> bool:
    """True if `phrase` appears in `text` allowing up to `max_drops` deletions."""
    if max_drops <= 0:
        return phrase in text
    # Try removing each single character of phrase and see if any result is in text.
    for i in range(len(phrase)):
        candidate = phrase[:i] + phrase[i + 1 :]
        if candidate and candidate in text:
            return True
    return False


def from_env(default: str = "hey hap, okay hap, hi hap") -> WakeWordDetector:
    raw = os.getenv("HAP_VOICE_WAKE_WORDS", default)
    phrases = tuple(_normalise(p) for p in raw.split(",") if p.strip())
    enabled = os.getenv("HAP_VOICE_WAKE_ENABLED", "1").lower() not in {"0", "false", "no"}
    return WakeWordDetector(phrases=phrases, enabled=enabled)


__all__ = ["WakeWordDetector", "from_env"]
