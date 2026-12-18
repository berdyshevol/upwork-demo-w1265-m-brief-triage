"""Signed workspace tokens.

The browser holds `bt_ws=<uuid>.<hmac>` (httpOnly). The REST import uses a
separate import key `<uuid>.<hmac('import:'+uuid)>`, so the curl example can be
shown without exposing the session cookie. DEMO_HANDLE_SECRET is a signing key
for these checks only, not a credential for any service.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import uuid

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def secret() -> bytes:
    s = os.environ.get("DEMO_HANDLE_SECRET")
    if not s:
        if os.environ.get("VERCEL"):
            raise RuntimeError("DEMO_HANDLE_SECRET is not set")
        s = "local-dev-only-secret"
    return s.encode()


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
