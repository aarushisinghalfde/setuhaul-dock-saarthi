"""Authentication (ADR-011). Local mode issues HS256 JWTs and keeps OTP challenges in the DB; cloud mode verifies
Cognito RS256 tokens (CUSTOM_AUTH for drivers, password + SMS MFA for staff) via JWKS.

Driver login: driver ID + booking code (6-char trip code, or the ORD reference) -> OTP to the phone on file
(password fallback). Only a driver with an ACTIVE trip can sign in, and the trip is re-checked on every call.
Every failure returns the same generic error. 5 failures lock the account for 15 minutes.
"""
from __future__ import annotations

import hashlib
import secrets
import time

import jwt

from capacity import repo
from capacity.engine import audit, new_id
from common.clock import add_minutes
from common.db import DB
from common.settings import get_settings
from scripts.load_seed import verify_password

LOCK_AFTER = 5
LOCK_MIN = 15
OTP_TTL_MIN = 5
TOKEN_TTL_S = 8 * 3600
ACTIVE_TRIP = ("IN_TRANSIT", "ASSIGNED", "WAITING", "IN_DOCK", "ARRIVED", "AT_GATE")


class AuthError(Exception):
    """Generic on purpose: never reveal which part was wrong."""

    def __init__(self, detail: str = "Sign-in failed. Check your driver ID and booking code.", status: int = 401):
        super().__init__(detail)
        self.detail, self.status = detail, status


def _h(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()


def _secret() -> str:
    s = get_settings().local_jwt_secret
    if not s:
        raise RuntimeError("LOCAL_JWT_SECRET is not set (local mode only; never used in the cloud)")
    if len(s.encode()) < 32:
        raise RuntimeError("LOCAL_JWT_SECRET must be at least 32 bytes (RFC 7518 §3.2); generate one with "
                           "python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
    return s


def issue_token(claims: dict, ttl_s: int = TOKEN_TTL_S) -> str:
    now = int(time.time())
    return jwt.encode({**claims, "iat": now, "exp": now + ttl_s, "iss": "docksaarthi-local"}, _secret(), algorithm="HS256")


def verify_token(token: str) -> dict:
    st = get_settings()
    if st.auth_mode == "local":
        try:
            return jwt.decode(token, _secret(), algorithms=["HS256"], issuer="docksaarthi-local")
        except jwt.PyJWTError as e:
            raise AuthError("Invalid or expired session.") from e
    return _verify_cognito(token)


def _verify_cognito(token: str) -> dict:
    """Cognito ID/access token check against the pool's JWKS (unverified offline)."""
    import os

    region = os.environ.get("COGNITO_REGION") or os.environ["AWS_REGION"]
    pool = os.environ["COGNITO_USER_POOL_ID"]
    client_id = os.environ.get("COGNITO_APP_CLIENT_ID") or os.environ["COGNITO_CLIENT_ID"]
    issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool}"
    jwks = jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json")
    key = jwks.get_signing_key_from_jwt(token).key
    c = jwt.decode(token, key, algorithms=["RS256"], issuer=issuer,
                   options={"verify_aud": False})  # access tokens carry client_id, not aud
    if c.get("client_id", c.get("aud")) != client_id:
        raise AuthError("Invalid session.")
    groups = c.get("cognito:groups", [])
    role = next((g for g in ("admin", "shift_manager", "coordinator", "driver") if g in groups), None)
    return {"sub": c["sub"], "role": role, "driver_id": c.get("custom:driver_id"), "shipment_id": c.get("custom:shipment_id"),
            "facility_ids": (c.get("custom:facility_ids") or "").split(",")}


# ------------------------------------------------------------------------------------------- driver
def _resolve_trip(t, driver_id: str, booking_code: str) -> dict | None:
    code = (booking_code or "").strip().upper().replace(" ", "")
    row = t.one("""SELECT tc.*, s.current_status, s.destination_facility_id FROM trip_codes tc
                   JOIN shipments s ON s.shipment_id = tc.shipment_id
                   WHERE (tc.code = :c OR tc.order_reference = :c) AND tc.driver_id = :d""", {"c": code, "d": driver_id})
    return row


def _locked(t, driver_id: str, now: str) -> bool:
    a = t.one("SELECT locked_until FROM driver_accounts WHERE driver_id = :d", {"d": driver_id})
    return bool(a and a["locked_until"] and a["locked_until"] > now)


def _fail(db: DB, driver_id: str, now: str):
    with db.tx() as t:
        t.run("UPDATE driver_accounts SET failed_attempts = failed_attempts + 1 WHERE driver_id = :d", {"d": driver_id})
        a = t.one("SELECT failed_attempts FROM driver_accounts WHERE driver_id = :d", {"d": driver_id})
        if a and a["failed_attempts"] >= LOCK_AFTER:
            t.run("UPDATE driver_accounts SET locked_until = :u, failed_attempts = 0 WHERE driver_id = :d",
                  {"u": add_minutes(now, LOCK_MIN), "d": driver_id})
        audit(t, driver_id, "driver", "login_refused", driver_id, now=now)


def driver_start(db: DB, driver_id: str, booking_code: str, now: str, method: str = "OTP") -> dict:
    """Step 1. Returns a challenge session. In local mode the OTP is also returned as `dev_otp` (never in the cloud)."""
    driver_id = (driver_id or "").strip().upper()
    with db.tx() as t:
        if _locked(t, driver_id, now):
            raise AuthError("Too many attempts. Try again in 15 minutes.", 429)
        trip = _resolve_trip(t, driver_id, booking_code)
        acct = t.one("SELECT * FROM driver_accounts WHERE driver_id = :d AND active = 1", {"d": driver_id})
    if not trip or not acct:
        _fail(db, driver_id, now)
        raise AuthError()
    if trip["revoked_at"] or trip["current_status"] not in ACTIVE_TRIP:
        _fail(db, driver_id, now)
        raise AuthError("This booking code has no active trip. Please contact your dispatch.", 403)
    otp = f"{secrets.randbelow(10**6):06d}"
    session = secrets.token_urlsafe(24)
    with db.tx() as t:
        t.run("""INSERT INTO auth_challenges (session, subject_kind, subject_id, shipment_id, otp_hash, created_at, expires_at)
                 VALUES (:s, 'DRIVER', :d, :sh, :h, :now, :exp)""",
              {"s": session, "d": driver_id, "sh": trip["shipment_id"], "h": _h(session + otp), "now": now,
               "exp": add_minutes(now, OTP_TTL_MIN)})
    phone = acct["phone"]
    out = {"challenge": "PASSWORD" if method == "PASSWORD" else "OTP", "session": session,
           "masked_phone": phone[:3] + "•••••" + phone[-3:]}
    if get_settings().auth_mode == "local" and method != "PASSWORD":
        out["dev_otp"] = otp  # local demo only: in the cloud Cognito sends it by SMS
    return out


def driver_verify(db: DB, session: str, now: str, otp: str | None = None, password: str | None = None) -> dict:
    with db.tx() as t:
        ch = t.one("SELECT * FROM auth_challenges WHERE session = :s AND subject_kind = 'DRIVER'", {"s": session})
    if not ch or ch["used"] or ch["expires_at"] <= now or ch["attempts"] >= 3:
        raise AuthError("Code expired. Please start again.")
    did = ch["subject_id"]
    ok = False
    if otp:
        ok = secrets.compare_digest(_h(session + otp.strip()), ch["otp_hash"])
    elif password:
        with db.tx() as t:
            acct = t.one("SELECT password_hash FROM driver_accounts WHERE driver_id = :d", {"d": did})
        ok = verify_password(password, acct["password_hash"] if acct else None)
    if not ok:
        with db.tx() as t:
            t.run("UPDATE auth_challenges SET attempts = attempts + 1 WHERE session = :s", {"s": session})
        _fail(db, did, now)
        raise AuthError("Wrong code.")
    with db.tx() as t:
        t.run("UPDATE auth_challenges SET used = 1 WHERE session = :s", {"s": session})
        t.run("UPDATE driver_accounts SET failed_attempts = 0 WHERE driver_id = :d", {"d": did})
        acct = t.one("SELECT preferred_lang FROM driver_accounts WHERE driver_id = :d", {"d": did})
        audit(t, did, "driver", "login", did, after={"shipment_id": ch["shipment_id"],
                                                     "method": "OTP" if otp else "PASSWORD"}, now=now)
    claims = {"sub": f"driver:{did}", "role": "driver", "driver_id": did, "shipment_id": ch["shipment_id"]}
    return {"access_token": issue_token(claims), "expires_in": TOKEN_TTL_S, "role": "driver", "driver_id": did,
            "trip_id": ch["shipment_id"], "lang": acct["preferred_lang"] if acct else "en"}


def trip_still_active(db: DB, shipment_id: str) -> bool:
    """Re-checked on every driver call: a cancelled or completed trip loses access immediately."""
    with db.tx() as t:
        s = t.one("SELECT current_status FROM shipments WHERE shipment_id = :s", {"s": shipment_id})
        code = t.one("SELECT revoked_at FROM trip_codes WHERE shipment_id = :s", {"s": shipment_id})
    return bool(s and s["current_status"] not in repo.TERMINAL_SHIPMENT and not (code and code["revoked_at"]))


# ------------------------------------------------------------------------------------------- staff
def staff_login(db: DB, username: str, password: str, now: str) -> dict:
    u = (username or "").strip().lower()
    with db.tx() as t:
        lock = t.one("SELECT * FROM staff_lockouts WHERE username = :u", {"u": u})
        acct = t.one("SELECT * FROM staff_accounts WHERE username = :u AND active = 1", {"u": u})
    if lock and lock["locked_until"] and lock["locked_until"] > now:
        raise AuthError("Too many attempts. Try again in 15 minutes.", 429)
    if not acct or not verify_password(password or "", acct["password_hash"]):
        with db.tx() as t:
            t.run("INSERT OR IGNORE INTO staff_lockouts (username) VALUES (:u)" + (
                "" if db.kind == "sqlite" else " ON CONFLICT DO NOTHING"), {"u": u})
            t.run("UPDATE staff_lockouts SET failed_attempts = failed_attempts + 1 WHERE username = :u", {"u": u})
            row = t.one("SELECT failed_attempts FROM staff_lockouts WHERE username = :u", {"u": u})
            if row["failed_attempts"] >= LOCK_AFTER:
                t.run("UPDATE staff_lockouts SET locked_until = :x, failed_attempts = 0 WHERE username = :u",
                      {"x": add_minutes(now, LOCK_MIN), "u": u})
            audit(t, u, "staff", "login_refused", u, now=now)
        raise AuthError("Sign-in failed.")
    otp = f"{secrets.randbelow(10**6):06d}"
    session = secrets.token_urlsafe(24)
    with db.tx() as t:
        t.run("""INSERT INTO auth_challenges (session, subject_kind, subject_id, otp_hash, created_at, expires_at)
                 VALUES (:s, 'STAFF', :u, :h, :now, :exp)""",
              {"s": session, "u": u, "h": _h(session + otp), "now": now, "exp": add_minutes(now, OTP_TTL_MIN)})
    out = {"challenge": "SMS_MFA", "session": session}
    if get_settings().auth_mode == "local":
        out["dev_otp"] = otp
    return out


def staff_verify(db: DB, session: str, otp: str, now: str) -> dict:
    import json

    with db.tx() as t:
        ch = t.one("SELECT * FROM auth_challenges WHERE session = :s AND subject_kind = 'STAFF'", {"s": session})
    if not ch or ch["used"] or ch["expires_at"] <= now or ch["attempts"] >= 3 or \
            not secrets.compare_digest(_h(session + (otp or "").strip()), ch["otp_hash"]):
        if ch:
            with db.tx() as t:
                t.run("UPDATE auth_challenges SET attempts = attempts + 1 WHERE session = :s", {"s": session})
        raise AuthError("Wrong or expired code.")
    with db.tx() as t:
        t.run("UPDATE auth_challenges SET used = 1 WHERE session = :s", {"s": session})
        acct = t.one("SELECT * FROM staff_accounts WHERE username = :u", {"u": ch["subject_id"]})
        audit(t, acct["username"], acct["role"], "login", acct["username"], now=now)
    facs = json.loads(acct["facility_ids"])
    claims = {"sub": f"staff:{acct['username']}", "role": acct["role"], "username": acct["username"],
              "name": acct["display_name"], "facility_ids": facs}
    return {"access_token": issue_token(claims), "expires_in": TOKEN_TTL_S, "role": acct["role"], "facility_ids": facs,
            "name": acct["display_name"]}


def system_token() -> str:
    """For the local scheduler loop only (cloud: AWS_IAM on /internal/*)."""
    return issue_token({"sub": "system:scheduler", "role": "system"}, ttl_s=300)


__all__ = ["AuthError", "driver_start", "driver_verify", "staff_login", "staff_verify", "verify_token",
           "trip_still_active", "issue_token", "system_token", "new_id"]
