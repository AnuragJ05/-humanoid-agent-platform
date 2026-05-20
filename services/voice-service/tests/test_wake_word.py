"""Wake-word matcher invariants."""

from __future__ import annotations

from app.wake_word import WakeWordDetector, from_env


def detector(*phrases: str) -> WakeWordDetector:
    return WakeWordDetector(phrases=phrases)


def test_exact_match_returns_phrase():
    d = detector("hey hap")
    assert d.matches("hey hap, what's up?") == "hey hap"


def test_case_insensitive():
    d = detector("hey hap")
    assert d.matches("Hey HAP, do something") == "hey hap"


def test_punctuation_is_stripped_before_matching():
    d = detector("hey hap")
    assert d.matches("Hey, HAP!") == "hey hap"


def test_no_match_returns_none():
    d = detector("hey hap")
    assert d.matches("Just rambling about the weather.") is None


def test_disabled_detector_never_matches():
    d = WakeWordDetector(phrases=("hey hap",), enabled=False)
    assert d.matches("hey hap") is None


def test_fuzzy_one_char_drop_still_matches():
    d = detector("hey hap")
    # "hey ap" should match "hey hap" with one drop ("h" missing).
    assert d.matches("hey ap turn the lights on") == "hey hap"


def test_multiple_phrases_pick_first_hit():
    d = detector("okay hap", "hey hap")
    assert d.matches("Okay HAP, schedule a meeting") == "okay hap"


def test_empty_text_returns_none():
    d = detector("hey hap")
    assert d.matches("") is None
    assert d.matches("   ") is None


def test_from_env_parses_csv(monkeypatch):
    monkeypatch.setenv("HAP_VOICE_WAKE_WORDS", "Hey HAP, Yo HAP")
    monkeypatch.setenv("HAP_VOICE_WAKE_ENABLED", "1")
    d = from_env()
    assert "hey hap" in d.phrases
    assert "yo hap" in d.phrases
    assert d.enabled is True


def test_from_env_disabled(monkeypatch):
    monkeypatch.setenv("HAP_VOICE_WAKE_ENABLED", "0")
    d = from_env()
    assert d.enabled is False
