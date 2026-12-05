"""Driver and staff sign-in (local mode): booking code + OTP, password fallback, active-trip gate, lockout."""
import sqlite3

import pytest

from gateway import auth


def code_for(db, shipment):
    return db.query("SELECT code FROM trip_codes WHERE shipment_id = :s", {"s": shipment})[0]["code"]


def test_driver_otp_login(db, now):
    st = auth.driver_start(db, "DRV006", code_for(db, "SHP1006"), now)
    assert st["challenge"] == "OTP" and "dev_otp" in st and "•" in st["masked_phone"]
    tok = auth.driver_verify(db, st["session"], now, otp=st["dev_otp"])
    c = auth.verify_token(tok["access_token"])
    assert c["role"] == "driver" and c["shipment_id"] == "SHP1006"


def test_booking_code_is_case_insensitive_and_order_reference_is_refused(db, now):
    auth.driver_start(db, "DRV006", code_for(db, "SHP1006").lower(), now)
    with pytest.raises(auth.AuthError):
        auth.driver_start(db, "drv006", "ord-260804-006", now)


def test_password_fallback(db, now, monkeypatch):
    st = auth.driver_start(db, "DRV006", code_for(db, "SHP1006"), now, method="PASSWORD")
    assert "dev_otp" not in st
    with pytest.raises(auth.AuthError):
        auth.driver_verify(db, st["session"], now, password="wrong")
    auth.driver_verify(db, st["session"], now, password="change-me-driver")


def test_wrong_driver_for_code_is_generic_error(db, now):
    with pytest.raises(auth.AuthError) as e:
        auth.driver_start(db, "DRV001", code_for(db, "SHP1006"), now)
    assert "driver ID and booking code" in e.value.detail


def test_cancelled_trip_cannot_sign_in(db, now):
    with pytest.raises(auth.AuthError) as e:
        auth.driver_start(db, "DRV008", code_for(db, "SHP1019"), now)
    assert e.value.status == 403


def test_completed_trip_cannot_sign_in(db, now):
    with pytest.raises(auth.AuthError):
        auth.driver_start(db, "DRV001", code_for(db, "SHP1001"), now)


def test_in_transit_trip_without_active_booking_cannot_sign_in(db, now):
    # SHP1012 is IN_TRANSIT in seed, but its current appointment is cancelled (no active dock booking).
    with pytest.raises(auth.AuthError) as e:
        auth.driver_start(db, "DRV012", code_for(db, "SHP1012"), now)
    assert e.value.status == 403
    assert "no open dock booking and no coordinator action pending" in e.value.detail
    with pytest.raises(auth.AuthError):
        auth.driver_signin(db, "DRV012", code_for(db, "SHP1012"), now)


def test_lockout_after_five_failures(db, now):
    for _ in range(5):
        with pytest.raises(auth.AuthError):
            auth.driver_start(db, "DRV006", "ZZZZZZ", now)
    with pytest.raises(auth.AuthError) as e:
        auth.driver_start(db, "DRV006", code_for(db, "SHP1006"), now)
    assert e.value.status == 429


def test_trip_gate_rechecked(db, now):
    assert auth.trip_still_active(db, "SHP1006")
    db.executescript("UPDATE shipments SET current_status = 'CANCELLED' WHERE shipment_id = 'SHP1006'")
    assert not auth.trip_still_active(db, "SHP1006")


def test_trip_gate_fails_without_active_booking(db):
    assert not auth.trip_still_active(db, "SHP1012")


def test_staff_login_mfa(db, now):
    st = auth.staff_login(db, "neha", "change-me-staff", now)
    tok = auth.staff_verify(db, st["session"], st["dev_otp"], now)
    c = auth.verify_token(tok["access_token"])
    assert c["role"] == "coordinator" and c["facility_ids"] == ["FAC-JAI-01"]
    with pytest.raises(auth.AuthError):
        auth.staff_verify(db, st["session"], st["dev_otp"], now)  # one-time


def test_staff_role_outside_console_roles_is_rejected(db, now):
    # Role is constrained at schema level; unsupported roles cannot be stored in staff_accounts.
    with pytest.raises(sqlite3.IntegrityError):
        db.executescript("UPDATE staff_accounts SET role = 'stakeholder' WHERE username = 'neha';")


def test_tampered_token_rejected():
    tok = auth.issue_token({"sub": "x", "role": "admin"})
    with pytest.raises(auth.AuthError):
        auth.verify_token(tok[:-3] + ("aaa" if not tok.endswith("aaa") else "bbb"))


# --- 28 Nov: driver ID + booking code signs in directly; no booking code -> SMS OTP (dev_otp locally) -------------
def test_driver_signin_with_booking_code(db, now):
    r = auth.driver_signin(db, "drv006", code_for(db, "SHP1006").lower(), now)
    assert r["trip_id"] == "SHP1006" and auth.verify_token(r["access_token"])["shipment_id"] == "SHP1006"


def test_driver_signin_rejects_wrong_code_and_other_drivers_code(db, now):
    with pytest.raises(auth.AuthError):
        auth.driver_signin(db, "DRV006", "ZZZZZZ", now)
    with pytest.raises(auth.AuthError):
        auth.driver_signin(db, "DRV001", code_for(db, "SHP1006"), now)
    with pytest.raises(auth.AuthError):
        auth.driver_signin(db, "DRV006", "", now)


def test_no_booking_code_gets_otp_for_the_active_trip(db, now):
    st = auth.driver_start(db, "DRV013", "", now)      # DRV013 has exactly one active trip (SHP1013)
    assert st["challenge"] == "OTP" and "trip_choices" not in st
    tok = auth.driver_verify(db, st["session"], now, otp=st["dev_otp"])
    assert tok["trip_id"] == "SHP1013"


def test_no_booking_code_with_two_active_trips_must_choose(db, now):
    trips = db.query("""SELECT tc.shipment_id FROM trip_codes tc JOIN shipments s USING (shipment_id)
                        JOIN appointments a ON a.shipment_id = s.shipment_id
                        WHERE tc.driver_id = 'DRV007' AND tc.revoked_at IS NULL
                          AND s.current_status IN ('IN_TRANSIT','ASSIGNED','WAITING','IN_DOCK','ARRIVED','AT_GATE')
                          AND a.is_current = 1
                          AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')""")
    if len(trips) < 2:
        pytest.skip("seed no longer has a driver on two active trips with active dock bookings")
    st = auth.driver_start(db, "DRV007", "", now)
    assert {c["shipment_id"] for c in st["trip_choices"]} == {t["shipment_id"] for t in trips}
    with pytest.raises(auth.AuthError):
        auth.driver_verify(db, st["session"], now, otp=st["dev_otp"])            # no choice made
    st = auth.driver_start(db, "DRV007", "", now)
    with pytest.raises(auth.AuthError):
        auth.driver_verify(db, st["session"], now, otp=st["dev_otp"], trip_choice="SHP1006")  # not this driver's
    st = auth.driver_start(db, "DRV007", "", now)
    pick = trips[0]["shipment_id"]
    assert auth.driver_verify(db, st["session"], now, otp=st["dev_otp"], trip_choice=pick)["trip_id"] == pick


def test_cognito_triggers_accept_only_a_fresh_unused_nonce(db, monkeypatch):
    import hashlib
    import json
    import time

    from gateway import cognito_triggers as ct

    nonce = "n0nce-for-test"
    now = int(time.time())
    db.query("SELECT 1")  # ensure the DB exists
    with db.tx() as t:
        t.run("""INSERT INTO cognito_handoffs (nonce_hash, username, claims, created_epoch, expires_epoch)
                 VALUES (:h, 'DRV006', :c, :n, :e)""",
              {"h": hashlib.sha256(nonce.encode()).hexdigest(), "c": json.dumps({"custom:driver_id": "DRV006"}),
               "n": now, "e": now + 120})
    ev = lambda ans, user="DRV006": {"userName": user, "request": {"challengeAnswer": ans}, "response": {}}  # noqa: E731
    assert ct.verify_auth_challenge_response(ev("wrong"), None)["response"]["answerCorrect"] is False
    assert ct.verify_auth_challenge_response(ev(nonce, "DRV001"), None)["response"]["answerCorrect"] is False
    assert ct.verify_auth_challenge_response(ev(nonce), None)["response"]["answerCorrect"] is True
    assert ct.verify_auth_challenge_response(ev(nonce), None)["response"]["answerCorrect"] is False  # single use
    out = ct.pre_token_generation({"userName": "DRV006", "request": {}, "response": {}}, None)
    claims = out["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]["claimsToAddOrOverride"]
    assert claims == {"custom:driver_id": "DRV006"}


def test_driver_signs_in_with_driver_id_and_booking_code_only(db, now):
    code = db.query("SELECT code FROM trip_codes WHERE shipment_id = 'SHP1013'")[0]["code"]
    assert auth.driver_signin(db, "drv013", code.lower(), now)["trip_id"] == "SHP1013"
    appt = db.query("SELECT appointment_id FROM appointments WHERE shipment_id = 'SHP1013' AND is_current = 1")[0]
    for guessable in ("ORD-260804-013", appt["appointment_id"]):        # order ID / dock booking ID: refused
        with pytest.raises(auth.AuthError):
            auth.driver_signin(db, "DRV013", guessable, now)
    with pytest.raises(auth.AuthError):
        auth.driver_signin(db, "DRV006", code, now)                          # someone else's booking code


def test_password_step_sends_no_passcode(db, now):
    st = auth.driver_start(db, "DRV013", "", now, method="PASSWORD")
    assert st["challenge"] == "PASSWORD" and "dev_otp" not in st


# --- 5 Dec: separate sign-ins: /staff for operations, /admin (password + authenticator) for engineering -----------
def _enroll_admin(db):
    from scripts.admin_mfa import enroll

    return enroll(db, "admin", None, "2026-08-04T10:00:00+05:30")


def test_admin_cannot_use_the_staff_sign_in(db, now):
    with pytest.raises(auth.AuthError) as e:
        auth.staff_login(db, "admin", "change-me-staff", now)
    assert e.value.status == 403 and "/admin" in e.value.detail


def test_admin_needs_password_and_authenticator_code(db, now):
    from common import totp

    secret = _enroll_admin(db)
    st = auth.admin_login(db, "admin", "change-me-staff", now)
    assert st["challenge"] == "TOTP" and "dev_otp" not in st
    with pytest.raises(auth.AuthError):
        auth.admin_verify(db, st["session"], "000000", now)                     # stolen password, no code
    code = totp.code_at(secret, totp.current_step())
    tok = auth.admin_verify(db, st["session"], code, now)
    assert tok["role"] == "admin"
    st2 = auth.admin_login(db, "admin", "change-me-staff", now)
    with pytest.raises(auth.AuthError):
        auth.admin_verify(db, st2["session"], code, now)                        # the same code cannot be reused


def test_coordinators_cannot_use_the_admin_sign_in(db, now):
    _enroll_admin(db)
    for user in ("neha", "anita"):
        with pytest.raises(auth.AuthError) as e:
            auth.admin_login(db, user, "change-me-staff", now)
        assert "Sign-in failed" in e.value.detail                              # same answer as a wrong password


def test_first_admin_sign_in_sets_up_the_authenticator_in_the_browser(db, now):
    from common import totp

    st = auth.admin_login(db, "admin", "change-me-staff", now)                  # nothing enrolled yet
    assert st["challenge"] == "TOTP_SETUP" and st["setup_key"] and st["otpauth"].startswith("otpauth://totp/")
    with pytest.raises(auth.AuthError):
        auth.admin_verify(db, st["session"], "000000", now)                     # must prove the key with a code
    assert not db.query("SELECT 1 FROM admin_mfa")
    first_key = st["setup_key"]
    st = auth.admin_login(db, "admin", "change-me-staff", now)                  # signing in again shows the SAME key
    assert st["setup_key"] == first_key
    tok = auth.admin_verify(db, st["session"], totp.code_at(first_key, totp.current_step()), now)
    assert tok["role"] == "admin" and db.query("SELECT 1 FROM admin_mfa WHERE username = 'admin'")
    again = auth.admin_login(db, "admin", "change-me-staff", now)                # enrolled: the key is never shown again
    assert again["challenge"] == "TOTP" and "setup_key" not in again


def test_driver_with_pending_coordinator_action_can_sign_in_and_loses_access_when_done(db, now):
    from capacity import engine

    code = code_for(db, "SHP1012")
    with pytest.raises(auth.AuthError):                                          # no booking, nothing pending
        auth.driver_signin(db, "DRV012", code, now)
    tid = engine.open_ticket(db, "SHP1012", "no_feasible_option", {}, now, driver_id="DRV012")
    assert auth.driver_signin(db, "DRV012", code, now)["trip_id"] == "SHP1012"  # coordinator action pending
    assert auth.trip_still_active(db, "SHP1012")
    with db.tx() as t:
        t.run("UPDATE escalation_tickets SET status = 'RESOLVED' WHERE ticket_id = :t", {"t": tid})
    assert not auth.trip_still_active(db, "SHP1012")                             # nothing open any more


def test_access_ends_when_the_trip_is_completed(db, now):
    assert auth.trip_still_active(db, "SHP1013")
    with db.tx() as t:
        t.run("UPDATE shipments SET current_status = 'COMPLETED' WHERE shipment_id = 'SHP1013'")
    assert not auth.trip_still_active(db, "SHP1013")


def test_admin_password_is_separate_from_the_staff_password(tmp_path, monkeypatch):
    from common.db import DB
    from scripts.load_seed import build

    monkeypatch.setenv("LOCAL_ADMIN_PASSWORD", "admin-only-password-123")
    db = DB(f"sqlite:///{tmp_path / 'a.db'}")
    build(db, reset=True)
    now = "2026-08-04T10:15:00+05:30"
    with pytest.raises(auth.AuthError):
        auth.admin_login(db, "admin", "change-me-staff", now)                    # the staff password is not enough
    assert auth.admin_login(db, "admin", "admin-only-password-123", now)["session"]
