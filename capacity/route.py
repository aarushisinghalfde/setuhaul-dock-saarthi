"""Route ETA from a one-time location snapshot: Geoapify truck routing, with a labelled straight-line estimate if
the routing service is unavailable. Pure function of (position, facility, time); storage is in gateway/service."""
from __future__ import annotations

import json
import math
import os
import urllib.parse
import urllib.request

from common.clock import add_minutes
from common.config import load


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    return 2 * r * math.asin(math.sqrt(math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))


def geoapify(lat: float, lon: float, flat: float, flon: float, key: str, timeout: float = 5.0) -> tuple[float, float]:
    """(distance_km, duration_min) for a truck from (lat, lon) to the facility gate."""
    q = urllib.parse.urlencode({"waypoints": f"{lat},{lon}|{flat},{flon}", "mode": "truck", "apiKey": key})
    with urllib.request.urlopen(f"https://api.geoapify.com/v1/routing?{q}", timeout=timeout) as r:
        props = json.loads(r.read())["features"][0]["properties"]
    return props["distance"] / 1000.0, props["time"] / 60.0


def route_eta(lat: float, lon: float, fac: dict, scenario_now: str, age_min: float = 0.0) -> dict:
    """Route ETA at the facility gate. `age_min`: how old the fix was when it arrived (the truck kept driving)."""
    cfg = load("facilities")["location"]
    if fac.get("lat") is None or fac.get("lon") is None:
        raise ValueError(f"no gate coordinates configured for {fac.get('facility_id')}")
    key = os.environ.get("GEOAPIFY_API_KEY")
    provider, error = "estimate", None
    if key:
        try:
            dist, dur = geoapify(lat, lon, float(fac["lat"]), float(fac["lon"]), key)
            provider = "geoapify"
        except Exception as e:  # noqa: BLE001 - routing down -> labelled estimate, never a failed chat
            error = f"{type(e).__name__}: {e}"[:200]
    if provider == "estimate":
        dist = haversine_km(lat, lon, float(fac["lat"]), float(fac["lon"])) * cfg["fallback_road_factor"]
        dur = dist / cfg["fallback_truck_kmh"] * 60
    remaining = max(0.0, dur - age_min)
    eta = add_minutes(scenario_now, round(remaining))
    return {"provider": provider, "distance_km": round(dist, 1), "duration_min": round(dur, 1), "route_eta": eta,
            "valid_until": add_minutes(scenario_now, cfg["valid_for_min"]), "error": error}
