"""Signed workspace tokens + request identity.

The browser holds `bt_ws=<uuid>.<hmac>` (httpOnly). The REST import uses a
separate import key `<uuid>.<hmac('import:'+uuid)>`, so the curl example can be
shown without exposing the session cookie. DEMO_HANDLE_SECRET is a signing key
for these checks only, not a credential for any service. It is required: a
missing, short or placeholder secret fails closed (HTTP 503), never falls back.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
import uuid

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
MIN_SECRET_LEN = 16
PLACEHOLDERS = ("change-me", "changeme", "secret", "password", "example", "placeholder", "xxx")


class ConfigError(RuntimeError):
    pass


def secret() -> bytes:
    s = os.environ.get("DEMO_HANDLE_SECRET", "")
    low = s.lower()
    if len(s) < MIN_SECRET_LEN or any(low.startswith(p) for p in PLACEHOLDERS):
        raise ConfigError("DEMO_HANDLE_SECRET must be a random value of at least 16 characters")
    return s.encode()


def cookie_secure() -> bool:
    """Secure cookies unless explicitly disabled for plain-http local runs (COOKIE_SECURE=0)."""
    return os.environ.get("COOKIE_SECURE", "1") != "0"


def _sig(label: str, ws: str) -> str:
    return hmac.new(secret(), f"{label}:{ws}".encode(), hashlib.sha256).hexdigest()[:32]


def new_workspace() -> str:
    return str(uuid.uuid4())


def session_token(ws: str) -> str:
    return f"{ws}.{_sig('session', ws)}"


def import_key(ws: str) -> str:
    return f"{ws}.{_sig('import', ws)}"


def _verify(label: str, token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    ws, sig = token.rsplit(".", 1)
    if not UUID_RE.match(ws):
        return None
    return ws if hmac.compare_digest(sig, _sig(label, ws)) else None


def verify_session(token: str | None) -> str | None:
    return _verify("session", token)


def verify_import_key(token: str | None) -> str | None:
    return _verify("import", token)


def trust_proxy_ip_header() -> bool:
    """x-real-ip is only meaningful behind a proxy that overwrites it (Vercel's edge does)."""
    return bool(os.environ.get("VERCEL")) or os.environ.get("TRUST_PROXY_IP_HEADER") == "1"


def _valid_ip(value: str | None) -> str | None:
    try:
        return str(ipaddress.ip_address((value or "").strip()))
    except ValueError:
        return None


def client_ip(headers, client_host: str | None) -> str:
    """Caller identity for rate limits. x-forwarded-for is never used (caller-controlled)."""
    if trust_proxy_ip_header():
        ip = _valid_ip(headers.get("x-real-ip"))
        if ip:
            return ip
    return _valid_ip(client_host) or (client_host or "unknown")[:64]
