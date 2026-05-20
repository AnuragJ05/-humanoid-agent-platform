from app.domain.signing import signing_key_from_secret


def test_deterministic_from_secret():
    a = signing_key_from_secret("hello")
    b = signing_key_from_secret("hello")
    assert a.encode() == b.encode()
    assert a.verify_key.encode() == b.verify_key.encode()


def test_different_secrets_diverge():
    a = signing_key_from_secret("a")
    b = signing_key_from_secret("b")
    assert a.encode() != b.encode()
