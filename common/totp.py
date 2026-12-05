"""RFC 6238 time-based one-time passwords (authenticator apps: Google Authenticator, Microsoft Authenticator, ...).
Used as the admin's second factor, so a stolen admin password alone does not open the engineering console."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

STEP_S = 30
DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    s = secret.strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    o = digest[-1] & 0x0F
    n = (struct.unpack(">I", digest[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return f"{n:0{DIGITS}d}"


def current_step(at: float | None = None) -> int:
    return int((time.time() if at is None else at) // STEP_S)


def verify(secret: str, code: str, last_step: int = 0, at: float | None = None, window: int = 1) -> int | None:
    """The matching time step (accepts ±`window` steps of clock drift), or None. A step at or before `last_step`
    is refused, so one code cannot be used twice."""
    code = (code or "").strip()
    if len(code) != DIGITS or not code.isdigit():
        return None
    now = current_step(at)
    for step in range(now - window, now + window + 1):
        if step > last_step and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str, issuer: str = "DockSaarthi") -> str:
    return (f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP_S}")
