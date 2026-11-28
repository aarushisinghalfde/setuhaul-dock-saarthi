"""One-time location snapshot -> truck route ETA (estimate provider offline), kept next to the driver's ETA."""
from datetime import UTC, datetime, timedelta

import pytest

from capacity import repo, route
from gateway import service

DRV = {"driver_id": "DRV006", "shipment_id": "SHP1006", "role": "driver", "sub": "driver:DRV006"}
NEAR_JAIPUR = (26.95, 75.75)  # ~22 km straight line from the Jaipur gate in config


def _now_utc(minutes_ago=0):
    return (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()


@pytest.fixture(autouse=True)
def _no_key(monkeypatch):
    monkeypatch.delenv("GEOAPIFY_API_KEY", raising=False)  # offline: labelled straight-line estimate


def test_delay_message_asks_for_location_once(db):
    r = service.send_message(db, DRV, "Traffic after Shahpura. Reaching around 11:20.")
    assert r["offers"] and r["client_action"] == "REQUEST_BROWSER_LOCATION"
    service.share_location(db, DRV, {"status": "ok", "lat": NEAR_JAIPUR[0], "lon": NEAR_JAIPUR[1], "accuracy_m": 50,
                                     "captured_at": _now_utc()})
    r2 = service.send_message(db, DRV, "still reaching around 11:20")
    assert r2.get("client_action") is None  # a fresh route ETA exists: do not ask again


def test_route_eta_is_kept_apart_and_the_later_eta_plans(db):
    service.send_message(db, DRV, "Reaching around 10:20")  # optimistic driver ETA
    out = service.share_location(db, DRV, {"status": "ok", "lat": NEAR_JAIPUR[0], "lon": NEAR_JAIPUR[1],
                                           "accuracy_m": 30, "captured_at": _now_utc()})
    loc = out["location"]
    assert loc["status"] == "OK" and loc["provider"] == "estimate" and 20 < loc["distance_km"] < 60
    with db.tx() as t:
        eta = repo.latest_eta(t, "SHP1006")
    assert eta["driver_eta"][11:16] == "10:20" and eta["route_eta"] == loc["route_eta"]
    assert eta["at"] == max(eta["driver_eta"], eta["route_eta"]) and eta["source"] == "ROUTE"
    assert out["offers"] and all("buffer_min" in o for o in out["offers"])
    assert all(o["start"] >= eta["at"] for o in out["offers"])  # never a slot before the truck can be there


@pytest.mark.parametrize("body,status", [
    ({"status": "denied"}, "DENIED"),
    ({"status": "unavailable"}, "UNAVAILABLE"),
    ({"status": "ok", "lat": 26.95, "lon": 75.75, "accuracy_m": 40, "captured_at": _now_utc(45)}, "STALE"),
    ({"status": "ok", "lat": 26.95, "lon": 75.75, "accuracy_m": 9000, "captured_at": _now_utc()}, "INACCURATE"),
])
def test_unusable_location_keeps_the_driver_eta(db, body, status):
    service.send_message(db, DRV, "Reaching around 11:20")
    out = service.share_location(db, DRV, body)
    assert out["location"]["status"] == status and out["messages"][0]["text"]
    with db.tx() as t:
        assert repo.latest_eta(t, "SHP1006")["source"] == "DRIVER_DECLARED"


def test_gate_in_beats_route_and_route_expires(db):
    service.send_message(db, DRV, "Reaching around 11:20")
    service.share_location(db, DRV, {"status": "ok", "lat": 26.95, "lon": 75.75, "accuracy_m": 30, "captured_at": _now_utc()})
    from common.clock import Clock

    Clock(db).advance(31 * 60)  # past valid_for_min
    with db.tx() as t:
        assert repo.latest_eta(t, "SHP1006")["source"] == "DRIVER_DECLARED"


def test_haversine_sane():
    assert 200 < route.haversine_km(26.91, 75.79, 28.46, 77.03) < 220  # Jaipur - Gurugram, straight line ~211 km
