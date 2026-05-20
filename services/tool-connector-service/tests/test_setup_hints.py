"""Setup hints for marketplace UI."""

from app.setup_hints import setup_hint_for_connector


def test_live_connector_short_circuits():
    h = setup_hint_for_connector("github", live=True)
    assert h == {"configured": True}


def test_github_mock_lists_env():
    h = setup_hint_for_connector("github", live=False)
    assert h["configured"] is False
    assert "GITHUB_TOKEN" in h["env_vars"]


def test_stub_marked():
    h = setup_hint_for_connector("gitlab", live=False)
    assert h["stub"] is True
