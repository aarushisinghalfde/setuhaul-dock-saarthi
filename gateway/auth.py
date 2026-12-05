"""Authentication (ADR-011). Local mode issues HS256 JWTs and keeps OTP challenges in the DB; cloud mode verifies
Cognito RS256 tokens (CUSTOM_AUTH for drivers, password + SMS MFA for staff) via JWKS.

Driver login: driver ID + booking code (6-char trip code, or the ORD reference) -> OTP to the phone on file
(password fallback). Only a driver with an ACTIVE trip and an ACTIVE dock booking can sign in, and the trip gate is
re-checked on every call.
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
STAFF_ROLES = ("coordinator", "shift_manager", "admin")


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
    role = c.get("custom:role") or next((g for g in ("admin", "shift_manager", "coordinator", "driver") if g in groups), None)
    if role is None:
        raise AuthError("Your account is missing an application role.", 403)
    if role == "driver":
        did = c.get("custom:driver_id")
        return {"sub": f"driver:{did}", "role": "driver", "driver_id": did, "shipment_id": c.get("custom:shipment_id")}
    if role not in STAFF_ROLES:
        raise AuthError("Console access is limited to coordinator, shift manager, or admin roles.", 403)
    user = c.get("custom:username") or c.get("username")
    return {"sub": f"staff:{user}", "role": role, "username": user, "name": c.get("custom:name", user),
            "facility_ids": [f for f in (c.get("custom:facility_ids") or "").split(",") if f]}


# ------------------------------------------------------------------------------------------- cloud (Cognito)
HANDOFF_TTL_S = 120


def _cloud() -> bool:
    return get_settings().auth_mode == "cognito"


def _cognito_token(db: DB, username: str, claims: dict) -> dict:
    """The gateway has already checked the person (trip gate, booking code, OTP/password, lockout). Sign them into
    Cognito with a single-use nonce that only this gateway knows; the Cognito triggers accept only that nonce and put
    `claims` into the token. The result is a real Cognito access token, which API Gateway's JWT authorizer verifies."""
    import json
    import os

    import boto3

    nonce = secrets.token_urlsafe(32)
    now = int(time.time())
    with db.tx() as t:
        t.run("""INSERT INTO cognito_handoffs (nonce_hash, username, claims, created_epoch, expires_epoch)
                 VALUES (:h, :u, :c, :now, :exp)""",
              {"h": hashlib.sha256(nonce.encode()).hexdigest(), "u": username, "c": json.dumps(claims),
               "now": now, "exp": now + HANDOFF_TTL_S})
    region = os.environ.get("COGNITO_REGION") or os.environ.get("AWS_REGION", "ap-south-1")
    client_id = os.environ["COGNITO_APP_CLIENT_ID"]
    cip = boto3.client("cognito-idp", region_name=region)
    try:
        r = cip.initiate_auth(AuthFlow="CUSTOM_AUTH", ClientId=client_id, AuthParameters={"USERNAME": username})
        r = cip.respond_to_auth_challenge(ClientId=client_id, ChallengeName="CUSTOM_CHALLENGE", Session=r["Session"],
                                          ChallengeResponses={"USERNAME": username, "ANSWER": nonce})
        res = r["AuthenticationResult"]
    except Exception as e:  # noqa: BLE001 - never leak Cognito internals to the caller
        import logging

        logging.getLogger("auth").warning("cognito handoff failed for %s: %s", username, type(e).__name__)
        raise AuthError("Sign-in is not set up for this account yet. Please contact dispatch.", 503) from e
    return {"access_token": res["AccessToken"], "expires_in": res.get("ExpiresIn", 3600)}


def _send_sms(phone: str | None, text: str) -> None:
    import os

    import boto3

    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) < 10:
        raise AuthError("No phone number on file. Use your password instead.", 400)
    phone = "+" + digits if (phone or "").strip().startswith("+") else "+91" + digits[-10:]  # E.164 for SNS
    try:
        boto3.client("sns", region_name=os.environ.get("AWS_REGION", "ap-south-1")).publish(
            PhoneNumber=phone, Message=text, MessageAttributes={
                "AWS.SNS.SMS.SMSType": {"DataType": "String", "StringValue": "Transactional"}})
    except Exception as e:  # noqa: BLE001
        raise AuthError("Could not send the code right now. Use your password instead.", 503) from e


# ------------------------------------------------------------------------------------------- driver
def _resolve_trip(t, driver_id: str, booking_code: str) -> dict | None:
    code = (booking_code or "").strip().upper().replace(" ", "")
    # Only the trip's booking code (random, on the trip sheet / SMS, revoked when the trip ends). Order IDs and dock
    # booking IDs are not accepted (5 Dec decision): they are sequential and easy to guess.
    row = t.one("""SELECT tc.*, s.current_status, s.destination_facility_id FROM trip_codes tc
                   JOIN shipments s ON s.shipment_id = tc.shipment_id
                   WHERE tc.code = :c AND tc.driver_id = :d""", {"c": code, "d": driver_id})
    return row


def _has_active_booking(t, shipment_id: str) -> bool:
    """Driver access rule (5 Dec): the trip has an open dock booking, OR a coordinator action is pending on it
    (an open ticket / call-back, or an approval waiting), so the driver can follow it up. Nothing open -> no access."""
    row = t.one(f"""SELECT 1 x FROM appointments
                    WHERE shipment_id = :s AND is_current = 1
                      AND appointment_status IN {repo.ACTIVE_APPT!r}""", {"s": shipment_id})
    return bool(row) or _coordinator_pending(t, shipment_id)


def _coordinator_pending(t, shipment_id: str) -> bool:
    row = t.one("""SELECT 1 x FROM escalation_tickets WHERE shipment_id = :s AND status IN ('OPEN', 'TAKEN', 'CALLBACK')
                   UNION ALL SELECT 1 x FROM approvals WHERE shipment_id = :s AND status = 'PENDING'
                   UNION ALL SELECT 1 x FROM holds WHERE shipment_id = :s AND status = 'PENDING_APPROVAL'""",
                {"s": shipment_id})
    return bool(row)


def _active_trips(t, driver_id: str) -> list[dict]:
    return t.all(f"""SELECT tc.shipment_id, tc.revoked_at, s.current_status, f.facility_name AS destination
                    FROM trip_codes tc JOIN shipments s ON s.shipment_id = tc.shipment_id
                    JOIN facilities f ON f.facility_id = s.destination_facility_id
                    WHERE tc.driver_id = :d AND tc.revoked_at IS NULL AND s.current_status IN {ACTIVE_TRIP!r}
                      AND (EXISTS (SELECT 1 FROM appointments a
                                   WHERE a.shipment_id = s.shipment_id AND a.is_current = 1
                                     AND a.appointment_status IN {repo.ACTIVE_APPT!r})
                           OR EXISTS (SELECT 1 FROM escalation_tickets k WHERE k.shipment_id = s.shipment_id
                                      AND k.status IN ('OPEN', 'TAKEN', 'CALLBACK'))
                           OR EXISTS (SELECT 1 FROM approvals p WHERE p.shipment_id = s.shipment_id AND p.status = 'PENDING'))
                    ORDER BY tc.shipment_id""", {"d": driver_id})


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
    """Step 1 when the driver has no order or booking ID. method PASSWORD sends nothing; method OTP texts a one-time
    passcode to the phone on file. Only local test runs (AUTH_MODE=local) return it as `dev_otp`, for automated tests;
    the cloud never does, and no screen shows it."""
    driver_id = (driver_id or "").strip().upper()
    with db.tx() as t:
        if _locked(t, driver_id, now):
            raise AuthError("Too many attempts. Try again in 15 minutes.", 429)
        acct = t.one("SELECT * FROM driver_accounts WHERE driver_id = :d AND active = 1", {"d": driver_id})
        if (booking_code or "").strip():
            trip = _resolve_trip(t, driver_id, booking_code)
        else:  # no booking code: OTP to the phone on file, for the driver's active trip
            trips = _active_trips(t, driver_id)
            trip = trips[0] if len(trips) == 1 else ({"shipment_id": None, "revoked_at": None, "current_status":
                                                     ACTIVE_TRIP[0], "choices": trips} if trips else None)
    if not trip or not acct:
        _fail(db, driver_id, now)
        raise AuthError()
    if trip["revoked_at"] or trip["current_status"] not in ACTIVE_TRIP:
        _fail(db, driver_id, now)
        raise AuthError("This booking code has no active trip. Please contact your dispatch.", 403)
    with db.tx() as t:
        has_booking = bool(trip.get("shipment_id")) and _has_active_booking(t, trip["shipment_id"])
    if not has_booking:
        _fail(db, driver_id, now)
        raise AuthError("This trip has no open dock booking and no coordinator action pending. Please contact your dispatch.", 403)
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
    if trip.get("choices"):  # two active trips (e.g. DRV004, DRV007): the driver picks one when verifying
        out["trip_choices"] = [{"shipment_id": c["shipment_id"], "destination": c["destination"]} for c in trip["choices"]]
    if method != "PASSWORD":
        if _cloud():
            _send_sms(phone, f"DockSaarthi sign-in code: {otp}. Valid {OTP_TTL_MIN} minutes. Do not share it.")
        else:
            out["dev_otp"] = otp  # local demo only
    return out


def driver_verify(db: DB, session: str, now: str, otp: str | None = None, password: str | None = None,
                  trip_choice: str | None = None) -> dict:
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
    shipment_id = ch["shipment_id"]
    if not shipment_id:  # signed in without a booking code and the driver has two active trips
        with db.tx() as t:
            ok_ids = {r["shipment_id"] for r in _active_trips(t, did)}
        if trip_choice not in ok_ids:
            raise AuthError("Please choose which trip you are on.", 400)
        shipment_id = trip_choice
    with db.tx() as t:
        t.run("UPDATE auth_challenges SET used = 1 WHERE session = :s", {"s": session})
        t.run("UPDATE driver_accounts SET failed_attempts = 0 WHERE driver_id = :d", {"d": did})
        acct = t.one("SELECT preferred_lang FROM driver_accounts WHERE driver_id = :d", {"d": did})
        audit(t, did, "driver", "login", did, after={"shipment_id": shipment_id,
                                                     "method": "OTP" if otp else "PASSWORD"}, now=now)
    return _driver_tokens(db, did, shipment_id, acct["preferred_lang"] if acct else "en")


def _driver_tokens(db: DB, did: str, shipment_id: str, lang: str) -> dict:
    claims = {"sub": f"driver:{did}", "role": "driver", "driver_id": did, "shipment_id": shipment_id}
    tok = _cognito_token(db, did, {"custom:role": "driver", "custom:driver_id": did,
                                   "custom:shipment_id": shipment_id}) if _cloud() else \
        {"access_token": issue_token(claims), "expires_in": TOKEN_TTL_S}
    return {**tok, "role": "driver", "driver_id": did, "trip_id": shipment_id, "lang": lang}


def driver_signin(db: DB, driver_id: str, booking_code: str, now: str) -> dict:
    """Normal driver sign-in (decided 28 Nov): driver ID + the trip's booking code, no SMS. The booking code is
    per trip and revoked when the trip ends, so the token is bound to that trip. Same lockout and trip gate."""
    driver_id = (driver_id or "").strip().upper()
    with db.tx() as t:
        if _locked(t, driver_id, now):
            raise AuthError("Too many attempts. Try again in 15 minutes.", 429)
        trip = _resolve_trip(t, driver_id, booking_code) if (booking_code or "").strip() else None
        acct = t.one("SELECT * FROM driver_accounts WHERE driver_id = :d AND active = 1", {"d": driver_id})
    if not trip or not acct:
        _fail(db, driver_id, now)
        raise AuthError()
    if trip["revoked_at"] or trip["current_status"] not in ACTIVE_TRIP:
        _fail(db, driver_id, now)
        raise AuthError("This booking code has no active trip. Please contact your dispatch.", 403)
    with db.tx() as t:
        has_booking = _has_active_booking(t, trip["shipment_id"])
    if not has_booking:
        _fail(db, driver_id, now)
        raise AuthError("This trip has no open dock booking and no coordinator action pending. Please contact your dispatch.", 403)
    with db.tx() as t:
        t.run("UPDATE driver_accounts SET failed_attempts = 0 WHERE driver_id = :d", {"d": driver_id})
        audit(t, driver_id, "driver", "login", driver_id, after={"shipment_id": trip["shipment_id"],
                                                                  "method": "BOOKING_CODE"}, now=now)
    return _driver_tokens(db, driver_id, trip["shipment_id"], acct["preferred_lang"])


def trip_still_active(db: DB, shipment_id: str) -> bool:
    """Re-checked on every driver call: cancelled/completed or unbooked trips lose access immediately."""
    with db.tx() as t:
        s = t.one("SELECT current_status FROM shipments WHERE shipment_id = :s", {"s": shipment_id})
        code = t.one("SELECT revoked_at FROM trip_codes WHERE shipment_id = :s", {"s": shipment_id})
        has_booking = _has_active_booking(t, shipment_id)
    return bool(s and s["current_status"] not in repo.TERMINAL_SHIPMENT and not (code and code["revoked_at"]) and has_booking)


# ------------------------------------------------------------------------------------------- staff
def _check_staff_password(db: DB, username: str, password: str, now: str) -> dict:
    """Password check with lockout, shared by the staff and admin sign-ins. Returns the account."""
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
    with db.tx() as t:
        t.run("UPDATE staff_lockouts SET failed_attempts = 0 WHERE username = :u", {"u": u})
    return acct


def staff_login(db: DB, username: str, password: str, now: str) -> dict:
    """Operations console (/staff): coordinators and shift managers only. Admins have their own sign-in (/admin)."""
    acct = _check_staff_password(db, username, password, now)
    u = acct["username"]
    if acct["role"] == "admin":
        raise AuthError("Admins sign in at /admin.", 403)
    if acct["role"] not in STAFF_ROLES:
        raise AuthError("Console access is not enabled for this role.", 403)
    otp = f"{secrets.randbelow(10**6):06d}"
    session = secrets.token_urlsafe(24)
    with db.tx() as t:
        t.run("""INSERT INTO auth_challenges (session, subject_kind, subject_id, otp_hash, created_at, expires_at)
                 VALUES (:s, 'STAFF', :u, :h, :now, :exp)""",
              {"s": session, "u": u, "h": _h(session + otp), "now": now, "exp": add_minutes(now, OTP_TTL_MIN)})
    out = {"challenge": "SMS_MFA", "session": session}
    if not _cloud():
        out["dev_otp"] = otp
        return out
    import os

    if os.environ.get("STAFF_MFA", "off") == "sms":
        _send_sms(acct["phone"], f"DockSaarthi staff sign-in code: {otp}. Valid {OTP_TTL_MIN} minutes.")
        return out
    # Pilot: staff second factor off until SMS (or an authenticator app) is set up; the password check above stands.
    with db.tx() as t:
        t.run("UPDATE auth_challenges SET used = 1 WHERE session = :s", {"s": session})
        audit(t, u, acct["role"], "login", u, reason="password only (pilot, STAFF_MFA=off)", now=now)
    return {"challenge": "NONE", **_staff_tokens(db, acct)}


def staff_verify(db: DB, session: str, otp: str, now: str) -> dict:
    with db.tx() as t:
        ch = t.one("SELECT * FROM auth_challenges WHERE session = :s AND subject_kind = 'STAFF'", {"s": session})
    if not ch or ch["used"] or ch["expires_at"] <= now or ch["attempts"] >= 3 or \
            not secrets.compare_digest(_h(session + (otp or "").strip()), ch["otp_hash"]):
        if ch:
            with db.tx() as t:
                t.run("UPDATE auth_challenges SET attempts = attempts + 1 WHERE session = :s", {"s": session})
        raise AuthError("Wrong or expired code.")
    with db.tx() as t:
        acct = t.one("SELECT * FROM staff_accounts WHERE username = :u", {"u": ch["subject_id"]})
        if acct["role"] == "admin":  # an admin challenge can only be completed at /admin with the authenticator code
            raise AuthError("Wrong or expired code.")
        t.run("UPDATE auth_challenges SET used = 1 WHERE session = :s", {"s": session})
        audit(t, acct["username"], acct["role"], "login", acct["username"], now=now)
    return _staff_tokens(db, acct)


# ------------------------------------------------------------------------------------------- admin (/admin)
def admin_login(db: DB, username: str, password: str, now: str) -> dict:
    """Engineering console (/admin): admin accounts only, password + authenticator code (always; even with a stolen
    password the second factor is still needed). Non-admins get the same failure as a wrong password."""
    acct = _check_staff_password(db, username, password, now)
    if acct["role"] != "admin":
        with db.tx() as t:
            audit(t, acct["username"], acct["role"], "admin_login_refused", acct["username"], now=now)
        raise AuthError("Sign-in failed.")
    from common import totp

    session = secrets.token_urlsafe(24)
    out: dict = {"challenge": "TOTP", "session": session}
    with db.tx() as t:  # no code is sent: the authenticator app makes it
        if not t.one("SELECT 1 x FROM admin_mfa WHERE username = :u", {"u": acct["username"]}):
            # first sign-in: show a setup key (only after the correct password); it is kept only when the admin proves
            # it with a valid code in admin_verify. A second sign-in before that shows the SAME key (5 Dec fix: a fresh
            # key per sign-in made the app entry from the first attempt fail with "Wrong or expired code").
            pend = t.one("SELECT secret FROM admin_mfa_pending WHERE username = :u", {"u": acct["username"]})
            secret = pend["secret"] if pend else totp.new_secret()
            if not pend:
                t.run("INSERT INTO admin_mfa_pending (username, secret, created_at) VALUES (:u, :s, :now)",
                      {"u": acct["username"], "s": secret, "now": now})
            out = {"challenge": "TOTP_SETUP", "session": session, "setup_key": secret,
                   "otpauth": totp.otpauth_uri(secret, acct["username"])}
        t.run("""INSERT INTO auth_challenges (session, subject_kind, subject_id, otp_hash, created_at, expires_at)
                 VALUES (:s, 'STAFF', :u, :h, :now, :exp)""",
              {"s": session, "u": acct["username"], "h": _h(session + secrets.token_hex(16)), "now": now,
               "exp": add_minutes(now, OTP_TTL_MIN)})
    return out


def admin_verify(db: DB, session: str, code: str, now: str) -> dict:
    from common import totp

    with db.tx() as t:
        ch = t.one("SELECT * FROM auth_challenges WHERE session = :s AND subject_kind = 'STAFF'", {"s": session})
        acct = t.one("SELECT * FROM staff_accounts WHERE username = :u", {"u": ch["subject_id"]}) if ch else None
        mfa = t.one("SELECT * FROM admin_mfa WHERE username = :u", {"u": ch["subject_id"]}) if ch else None
        pending = None if mfa or not ch else t.one("SELECT * FROM admin_mfa_pending WHERE username = :u",
                                                   {"u": ch["subject_id"]})
    secret, last = (mfa["secret"], int(mfa["last_step"] or 0)) if mfa else ((pending["secret"], 0) if pending else (None, 0))
    step = totp.verify(secret, code, last) if secret else None
    if not ch or not acct or acct["role"] != "admin" or ch["used"] or ch["expires_at"] <= now or ch["attempts"] >= 3 \
            or step is None:
        if ch:
            with db.tx() as t:
                t.run("UPDATE auth_challenges SET attempts = attempts + 1 WHERE session = :s", {"s": session})
        raise AuthError("Wrong or expired code.")
    with db.tx() as t:
        t.run("UPDATE auth_challenges SET used = 1 WHERE session = :s", {"s": session})
        if mfa:
            t.run("UPDATE admin_mfa SET last_step = :st WHERE username = :u", {"st": step, "u": acct["username"]})
        else:  # first sign-in: the code proves the app holds the key, so keep it from now on
            t.run("INSERT INTO admin_mfa (username, secret, created_at, last_step) VALUES (:u, :s, :now, :st)",
                  {"u": acct["username"], "s": secret, "now": now, "st": step})
            t.run("DELETE FROM admin_mfa_pending WHERE username = :u", {"u": acct["username"]})
            audit(t, acct["username"], "admin", "admin_mfa_enrolled", acct["username"], now=now)
        audit(t, acct["username"], "admin", "login", acct["username"], reason="password + authenticator", now=now)
    return _staff_tokens(db, acct)


def _staff_tokens(db: DB, acct: dict) -> dict:
    import json

    if acct["role"] not in STAFF_ROLES:
        raise AuthError("Console access is not enabled for this role.", 403)
    facs = json.loads(acct["facility_ids"])
    claims = {"sub": f"staff:{acct['username']}", "role": acct["role"], "username": acct["username"],
              "name": acct["display_name"], "facility_ids": facs}
    tok = _cognito_token(db, acct["username"], {
        "custom:role": acct["role"], "custom:username": acct["username"], "custom:name": acct["display_name"],
        "custom:facility_ids": ",".join(facs)}) if _cloud() else {"access_token": issue_token(claims), "expires_in": TOKEN_TTL_S}
    return {**tok, "role": acct["role"], "facility_ids": facs, "name": acct["display_name"]}


def system_token() -> str:
    """For the local scheduler loop only (cloud: AWS_IAM on /internal/*)."""
    return issue_token({"sub": "system:scheduler", "role": "system"}, ttl_s=300)


__all__ = ["AuthError", "driver_start", "driver_verify", "driver_signin", "staff_login", "staff_verify", "admin_login",
           "admin_verify", "verify_token",
           "trip_still_active", "issue_token", "system_token", "new_id"]
