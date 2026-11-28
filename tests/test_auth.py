"""Driver and staff sign-in (local mode): booking code + OTP, password fallback, active-trip gate, lockout."""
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


def test_order_reference_also_works_and_code_is_case_insensitive(db, now):
    auth.driver_start(db, "drv006", "ord-260804-006", now)
    auth.driver_start(db, "DRV006", code_for(db, "SHP1006").lower(), now)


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


def test_staff_login_mfa(db, now):
    st = auth.staff_login(db, "neha", "change-me-staff", now)
    tok = auth.staff_verify(db, st["session"], st["dev_otp"], now)
    c = auth.verify_token(tok["access_token"])
    assert c["role"] == "coordinator" and c["facility_ids"] == ["FAC-JAI-01"]
    with pytest.raises(auth.AuthError):
        auth.staff_verify(db, st["session"], st["dev_otp"], now)  # one-time


def test_tampered_token_rejected():
    tok = auth.issue_token({"sub": "x", "role": "admin"})
    with pytest.raises(auth.AuthError):
        auth.verify_token(tok[:-3] + ("aaa" if not tok.endswith("aaa") else "bbb"))
