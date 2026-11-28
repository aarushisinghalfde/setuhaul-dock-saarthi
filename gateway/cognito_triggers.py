"""Cognito CUSTOM_AUTH Lambda triggers for driver sign-in (cloud). Unverified offline (needs a Cognito pool).

Flow: the SPA calls InitiateAuth(CUSTOM_AUTH, USERNAME=driver_id, booking_code in ClientMetadata)
 -> Define: issue CUSTOM_CHALLENGE (max 3 tries)
 -> Create: check the booking code maps to this driver's ACTIVE trip, send an SMS OTP via SNS (or mark PASSWORD)
 -> Verify: compare the OTP (or the password hash) -> tokens
 -> PreTokenGeneration: add custom:driver_id and custom:shipment_id to the token claims.
PreAuthentication (trip gate): a driver without an active trip is refused before any challenge is sent;
staff (coordinator/shift_manager/admin groups) pass through.
"""
from __future__ import annotations

import hashlib
import secrets

from common.secrets import load_ssm_secrets

load_ssm_secrets()  # DATABASE_URL etc. from SSM SecureString (cold start), as the gateway does

from common.db import DB  # noqa: E402 - after secrets are in the environment

# kept here (not imported from gateway.auth) so the trigger zip stays small: only common/ + psycopg
ACTIVE_TRIP = ("IN_TRANSIT", "ASSIGNED", "WAITING", "IN_DOCK", "ARRIVED", "AT_GATE")


def define_auth_challenge(event, context):
    sessions = event["request"].get("session", [])
    if sessions and sessions[-1].get("challengeResult") is True:
        event["response"].update(issueTokens=True, failAuthentication=False)
    elif len(sessions) >= 3:
        event["response"].update(issueTokens=False, failAuthentication=True)
    else:
        event["response"].update(issueTokens=False, failAuthentication=False, challengeName="CUSTOM_CHALLENGE")
    return event


def create_auth_challenge(event, context):
    import boto3

    driver_id = event["userName"].upper()
    code = (event["request"].get("clientMetadata") or {}).get("booking_code", "").strip().upper()
    db = DB()
    trip = db.query("""SELECT tc.shipment_id, s.current_status FROM trip_codes tc JOIN shipments s USING (shipment_id)
                       WHERE (tc.code = :c OR tc.order_reference = :c) AND tc.driver_id = :d AND tc.revoked_at IS NULL""",
                    {"c": code, "d": driver_id})
    ok = bool(trip) and trip[0]["current_status"] in ACTIVE_TRIP
    otp = f"{secrets.randbelow(10**6):06d}"
    if ok:
        phone = event["request"]["userAttributes"].get("phone_number")
        boto3.client("sns").publish(PhoneNumber=phone, Message=f"DockSaarthi code: {otp}. Valid 5 minutes.")
    salt = secrets.token_hex(8)
    event["response"].update(
        publicChallengeParameters={"challenge": "OTP" if ok else "DENIED"},
        privateChallengeParameters={"h": hashlib.sha256((salt + otp).encode()).hexdigest() if ok else "x", "salt": salt,
                                    "shipment_id": trip[0]["shipment_id"] if ok else ""},
        challengeMetadata="OTP")
    return event


def verify_auth_challenge_response(event, context):
    p = event["request"]["privateChallengeParameters"]
    ans = (event["request"].get("challengeAnswer") or "").strip()
    event["response"]["answerCorrect"] = p.get("h") != "x" and secrets.compare_digest(
        hashlib.sha256((p["salt"] + ans).encode()).hexdigest(), p["h"])
    return event


def pre_token_generation(event, context):
    attrs = event["request"]["userAttributes"]
    event["response"]["claimsOverrideDetails"] = {"claimsToAddOrOverride": {
        "custom:driver_id": attrs.get("custom:driver_id", event["userName"].upper()),
        "custom:shipment_id": attrs.get("custom:shipment_id", ""),
    }}
    return event


def pre_authentication(event, context):
    attrs = event["request"].get("userAttributes", {})
    if attrs.get("custom:role", "driver") != "driver":
        return event
    driver_id = attrs.get("custom:driver_id", event["userName"]).upper()
    rows = DB().query("""SELECT 1 AS x FROM trip_codes tc JOIN shipments s USING (shipment_id)
                         WHERE tc.driver_id = :d AND tc.revoked_at IS NULL AND s.current_status IN
                         ('IN_TRANSIT','ASSIGNED','WAITING','IN_DOCK','ARRIVED','AT_GATE')""", {"d": driver_id})
    if not rows:
        raise Exception("No active trip for this driver.")  # Cognito turns this into a generic sign-in error
    return event
