import time

import pytest

from hap_shared.errors import AuthenticationError
from hap_shared.security.jwt import decode_internal_jwt, mint_internal_jwt


def test_round_trip():
    token = mint_internal_jwt(
        secret="s", alg="HS256",
        sub="u", tenant_id="t", roles=["developer"], permissions=["a:b"],
        issuer="hap://gw", audience="agent-service",
        request_id="r-1",
    )
    decoded = decode_internal_jwt(
        token, secret="s", alg="HS256",
        expected_audience="agent-service", expected_issuer="hap://gw",
    )
    assert decoded.sub == "u"
    assert decoded.tenant_id == "t"
    assert decoded.roles == ("developer",)
    assert "a:b" in decoded.permissions


def test_audience_mismatch_rejected():
    token = mint_internal_jwt(
        secret="s", alg="HS256",
        sub="u", tenant_id="t", roles=[], permissions=[],
        issuer="hap://gw", audience="agent-service",
        request_id="r",
    )
    with pytest.raises(AuthenticationError):
        decode_internal_jwt(
            token, secret="s", alg="HS256",
            expected_audience="execution-service",
        )


def test_expired_rejected():
    token = mint_internal_jwt(
        secret="s", alg="HS256",
        sub="u", tenant_id="t", roles=[], permissions=[],
        issuer="hap://gw", audience="x",
        request_id="r", ttl_seconds=-10,
    )
    time.sleep(0.01)
    with pytest.raises(AuthenticationError):
        decode_internal_jwt(token, secret="s", alg="HS256", expected_audience="x")
