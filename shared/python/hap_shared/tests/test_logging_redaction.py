from hap_shared.logging import _redact  # type: ignore[attr-defined]


def test_password_key_redacted():
    out = _redact(None, "_", {"password": "hunter2", "ok": 1})
    assert out["password"] == "***REDACTED***"
    assert out["ok"] == 1


def test_bearer_value_redacted():
    out = _redact(None, "_", {"h": "Bearer abc.def.ghi"})
    assert "***REDACTED***" in out["h"]


def test_nested_redaction():
    out = _redact(None, "_", {"a": {"api_key": "sk-aaaaaaaaaaaaaaaaaaaaa"}})
    assert out["a"]["api_key"] == "***REDACTED***"
