"""Cognito CUSTOM_AUTH Lambda triggers (cloud).

All checks (trip gate, booking code, SMS OTP or password, lockout, audit) run in the gateway (gateway/auth.py), which is
tested offline. When they pass, the gateway signs the person into Cognito with a single-use nonce
(table cognito_handoffs, hash only, 120 s):
 -> Define: issue one CUSTOM_CHALLENGE (fail after 3 tries)
 -> Create: no SMS here; the challenge is the gateway's nonce
 -> Verify: the nonce must be unused, unexpired and issued for this username; it is consumed
 -> PreTokenGeneration (V2_0): the claims the gateway stored with the nonce (role, driver/trip or facilities) go into
    the access and ID tokens.
PreAuthentication: drivers (DRV...) must still have an active trip (defence in depth; the gateway checks first).
"""
from __future__ import annotations

import hashlib
import json
import time

from common.secrets import load_ssm_secrets

load_ssm_secrets()  # DATABASE_URL etc. from SSM SecureString (cold start), as the gateway does

from common.db import DB  # noqa: E402 - after secrets are in the environment

# kept here (not imported from gateway.auth) so the trigger zip stays small: only common/ + psycopg
ACTIVE_TRIP = ("IN_TRANSIT", "ASSIGNED", "WAITING", "IN_DOCK", "ARRIVED", "AT_GATE")


def _h(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()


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
    event["response"].update(publicChallengeParameters={"challenge": "HANDOFF"}, privateChallengeParameters={},
                             challengeMetadata="HANDOFF")
    return event


def verify_auth_challenge_response(event, context):
    nonce = (event["request"].get("challengeAnswer") or "").strip()
    user = event["userName"]
    now = int(time.time())
    ok = False
    if nonce:
        with DB().tx() as t:
            ok = t.run("""UPDATE cognito_handoffs SET used_epoch = :now
                          WHERE nonce_hash = :h AND LOWER(username) = LOWER(:u) AND used_epoch IS NULL
                            AND expires_epoch >= :now""", {"now": now, "h": _h(nonce), "u": user}) == 1
    event["response"]["answerCorrect"] = ok
    return event


def pre_token_generation(event, context):
    """V2_0 event: put the claims the gateway stored with the (just consumed) nonce into both tokens."""
    rows = DB().query("""SELECT claims FROM cognito_handoffs WHERE LOWER(username) = LOWER(:u) AND used_epoch >= :t
                         ORDER BY used_epoch DESC LIMIT 1""", {"u": event["userName"], "t": int(time.time()) - 60})
    claims = json.loads(rows[0]["claims"]) if rows else {}
    claims = {k: str(v) for k, v in claims.items()}
    event["response"]["claimsAndScopeOverrideDetails"] = {
        "accessTokenGeneration": {"claimsToAddOrOverride": claims},
        "idTokenGeneration": {"claimsToAddOrOverride": claims},
    }
    return event


def pre_authentication(event, context):
    user = event["userName"].upper()
    if not user.startswith("DRV"):
        return event  # staff: the gateway has checked the password (and MFA when enabled)
    rows = DB().query(f"""SELECT 1 AS x FROM trip_codes tc JOIN shipments s USING (shipment_id)
                         WHERE tc.driver_id = :d AND tc.revoked_at IS NULL AND s.current_status IN {ACTIVE_TRIP!r}""",
                      {"d": user})
    if not rows:
        raise Exception("No active trip for this driver.")  # Cognito turns this into a generic sign-in error
    return event
