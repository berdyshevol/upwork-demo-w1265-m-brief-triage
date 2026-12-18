import pytest

from app import security


@pytest.mark.parametrize("value", ["", "short", "change-me-in-production", "changeme-but-long-enough-xx", "secret-secret-secret"])
def test_missing_short_or_placeholder_secret_fails_closed(monkeypatch, value):
    monkeypatch.setenv("DEMO_HANDLE_SECRET", value)
    with pytest.raises(security.ConfigError):
        security.session_token("00000000-0000-4000-8000-000000000000")


def test_tokens_verify_and_are_not_interchangeable(monkeypatch):
    monkeypatch.setenv("DEMO_HANDLE_SECRET", "a-real-random-value-0123456789")
    ws = security.new_workspace()
    assert security.verify_session(security.session_token(ws)) == ws
    assert security.verify_import_key(security.import_key(ws)) == ws
    assert security.verify_session(security.import_key(ws)) is None
    monkeypatch.setenv("DEMO_HANDLE_SECRET", "another-random-value-987654321")
    assert security.verify_session(security.session_token(ws).replace("x", "x")) == ws  # re-signed with new key
    assert security.verify_import_key(f"{ws}.{'0' * 32}") is None


def test_cookie_secure_by_default(monkeypatch):
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    assert security.cookie_secure() is True
    monkeypatch.setenv("COOKIE_SECURE", "0")
    assert security.cookie_secure() is False


def test_ip_headers_trusted_only_behind_a_known_proxy(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("TRUST_PROXY_IP_HEADER", raising=False)
    assert security.client_ip({"x-real-ip": "5.6.7.8", "x-forwarded-for": "1.2.3.4"}, "9.9.9.9") == "9.9.9.9"
    monkeypatch.setenv("VERCEL", "1")
    assert security.client_ip({"x-real-ip": "5.6.7.8"}, "9.9.9.9") == "5.6.7.8"
    assert security.client_ip({"x-real-ip": "not-an-ip; drop"}, "9.9.9.9") == "9.9.9.9"
    assert security.client_ip({"x-forwarded-for": "1.2.3.4"}, "9.9.9.9") == "9.9.9.9"
