"""Seeded synthetic data (seed 42), added on top of the supplied snapshot, never replacing it (assumption A9).

1. Scale network: 4 more facilities so the pilot design is tested at 6 facilities / 32 docks (assumption A8).
2. A spike: `--spike N` late-truck requests in a 30-minute window spread over the network.
3. ETA history for the ETA-slip risk model (models/eta_slip.py): one row per past trip with features and whether
   the driver's declared ETA slipped by more than 20 minutes.

    python -m generator.generate --spike 35          # adds network + spike to the working DB
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

from common.clock import add_minutes
from common.db import DB
from common.settings import ROOT

SYN_FACILITIES = [
    ("FAC-SYN-01", "SetuHaul Bhiwandi Warehousing Hub", "Bhiwandi", "Maharashtra", 6),
    ("FAC-SYN-02", "SetuHaul JNPT Nhava Sheva CFS", "Navi Mumbai", "Maharashtra", 5),
    ("FAC-SYN-03", "SetuHaul Taloja MIDC DC", "Navi Mumbai", "Maharashtra", 6),
    ("FAC-SYN-04", "SetuHaul Turbhe APMC Hub", "Navi Mumbai", "Maharashtra", 6),
]  # 23 docks + the snapshot's 9 = 32
DOCK_MIX = ["STANDARD", "STANDARD", "STANDARD", "STANDARD", "REEFER", "HEAVY"]
DAY = "2026-08-04"
TZ = "+05:30"


def ts(h: int, m: int = 0) -> str:
    return f"{DAY}T{h:02d}:{m:02d}:00{TZ}"


# Case study scale (brief p.1): 6 facilities / 32 docks. The snapshot has 2 facilities / 9 docks (Jaipur 6, Gurugram 3);
# the synthetic network adds the other 4 facilities / 23 docks, placed at real Mumbai-region logistics belts
# (hypothetical SetuHaul sites; gate coordinates in config/facilities.yaml).
MUMBAI_FACILITIES = SYN_FACILITIES


def add_network(db: DB, rng: random.Random, fill: float = 0.55, facilities=None) -> dict:
    facilities = facilities or SYN_FACILITIES
    n_slots = n_appts = 0
    with db.tx() as t:
        if t.one("SELECT 1 AS x FROM facilities WHERE facility_id = :f", {"f": facilities[0][0]}):
            for fid, name, city, state, _ in facilities:  # an older network keeps its docks but gets today's names
                t.run("UPDATE facilities SET facility_name = :n, city = :c, state = :s WHERE facility_id = :f",
                      {"n": name, "c": city, "s": state, "f": fid})
            return {"skipped": True}
        for fid, name, city, state, ndocks in facilities:
            t.run("""INSERT INTO facilities (facility_id, facility_name, city, state, timezone, open_time, close_time,
                     checkin_grace_min, default_unload_min, active_flag)
                     VALUES (:f, :n, :c, :s, 'Asia/Kolkata', '06:00', '22:00', 30, 60, 1)""",
                  {"f": fid, "n": name, "c": city, "s": state})
            t.run("INSERT INTO facility_config (facility_id) VALUES (:f)", {"f": fid})
            for i in range(ndocks):
                kind = DOCK_MIX[i % len(DOCK_MIX)]
                did = f"DOCK-{fid[-6:]}-D{i + 1}"
                t.run("""INSERT INTO docks (dock_id, facility_id, dock_code, dock_type, supports_refrigerated,
                         max_vehicle_weight_kg, dock_status) VALUES (:d, :f, :c, :k, :r, :w, 'ACTIVE')""",
                      {"d": did, "f": fid, "c": f"D{i + 1}", "k": kind, "r": int(kind == "REEFER"),
                       "w": 35000 if kind == "HEAVY" else 22000})
                for h in range(8, 22):
                    sid = f"SLOT-{fid[-6:]}-D{i + 1}-{h:02d}"
                    t.run("""INSERT INTO appointment_slots (slot_id, facility_id, dock_id, slot_start_ts, slot_end_ts,
                             slot_status, created_at) VALUES (:s, :f, :d, :a, :b, 'OPEN', :now)""",
                          {"s": sid, "f": fid, "d": did, "a": ts(h), "b": ts(h + 1), "now": ts(6)})
                    n_slots += 1
                    if h >= 11 and rng.random() < fill:
                        n_appts += _booked(t, rng, fid, did, kind, sid, h)
    return {"facilities": len(SYN_FACILITIES), "slots": n_slots, "existing_bookings": n_appts}


def _shipment(t, rng, sid, fid, kind, eta, unload, prio, status="IN_TRANSIT"):
    drv = f"DRVS{sid[-4:]}"
    t.run("""INSERT INTO drivers (driver_id, carrier_id, driver_name, phone, licence_number, home_base_city, driver_status)
             VALUES (:d, 'CAR001', :n, :p, :l, 'Synthetic', 'ACTIVE')""",
          {"d": drv, "n": f"Synthetic Driver {sid[-4:]}", "p": f"+91-95{_COUNTER['n']:08d}", "l": f"SYN{sid[-4:]}"})
    weight = rng.randint(26000, 32000) if kind == "HEAVY" else rng.randint(6000, 20000)
    veh = f"VEHS{sid[-4:]}"
    vtype = {"HEAVY": "HEAVY_40", "REEFER": "REEFER_32"}.get(kind, "32FT_SXL")
    t.run("""INSERT INTO vehicles (vehicle_id, carrier_id, vehicle_type_code, registration_number, capacity_kg,
             refrigeration_capable, active_flag) VALUES (:v, 'CAR001', :vt, :reg, :cap, :rf, 1)""",
          {"v": veh, "vt": vtype, "reg": f"RJ00SY{sid[-4:]}", "cap": max(weight, 15000), "rf": int(kind == "REEFER")})
    t.run("""INSERT INTO shipments (shipment_id, order_reference, carrier_id, driver_id, vehicle_id, origin_name,
             origin_city, destination_facility_id, customer_name, product_category, load_weight_kg, pallet_count,
             required_dock_type, temperature_control_required, priority_code, planned_departure_ts, original_eta_ts,
             latest_eta_ts, expected_unload_min, current_status, created_at, updated_at)
             VALUES (:s, :o, 'CAR001', :d, :v, 'Synthetic origin', 'Synthetic', :f, 'Synthetic Retail', 'FMCG', :w, 20,
             :k, :tc, :p, :dep, :eta, :eta, :u, :st, :now, :now)""",
          {"s": sid, "o": f"ORD-SYN-{sid[-4:]}", "d": drv, "v": veh, "f": fid, "w": weight,
           "k": kind if kind != "STANDARD" else "STANDARD", "tc": int(kind == "REEFER"), "p": prio,
           "dep": add_minutes(eta, -240), "eta": eta, "u": unload, "st": status, "now": ts(6)})
    return drv


_COUNTER = {"n": 0}


def _next_id(prefix="SHPS") -> str:
    _COUNTER["n"] += 1
    return f"{prefix}{_COUNTER['n']:04d}"


def _booked(t, rng, fid, did, kind, slot_id, h) -> int:
    sid = _next_id()
    _shipment(t, rng, sid, fid, kind, ts(h, 0), rng.choice([40, 45, 50]), rng.choice(["NORMAL", "NORMAL", "LOW", "HIGH"]))
    aid = f"APTS{sid[-4:]}"
    t.run("""INSERT INTO appointments (appointment_id, shipment_id, slot_id, appointment_status, booking_source,
             is_current, booked_at, confirmed_at, updated_at) VALUES (:a, :s, :sl, 'CONFIRMED', 'PLANNER', 1, :now, :now, :now)""",
          {"a": aid, "s": sid, "sl": slot_id, "now": ts(6)})
    t.run("""INSERT INTO slot_claims (claim_id, slot_id, holder_kind, holder_id, shipment_id, claim_kind, block_start,
             tail_end, active, created_at) VALUES (:c, :sl, 'APPOINTMENT', :a, :s, 'SINGLE', :st, :tail, 1, :now)""",
          {"c": f"CLMS{sid[-4:]}", "sl": slot_id, "a": aid, "s": sid, "st": ts(h), "tail": ts(h, 55), "now": ts(6)})
    return 1


def add_spike(db: DB, rng: random.Random, n: int, now: str, facilities=None) -> list[dict]:
    """n late trucks reporting within 30 minutes of `now`. Each already had a booking it will now miss."""
    reqs = []
    facs = [f[0] for f in (facilities or SYN_FACILITIES)]
    with db.tx() as t:
        for _ in range(n):
            fid = rng.choice(facs)
            kind = rng.choices(["STANDARD", "REEFER", "HEAVY"], weights=[8, 1, 1])[0]
            delay = rng.choice([30, 45, 60, 75, 90, 120])
            eta = add_minutes(now, delay)
            sid = _next_id("SHPK")
            prio = rng.choices(["CRITICAL", "HIGH", "NORMAL", "LOW"], weights=[1, 3, 5, 1])[0]
            unload = rng.choice([45, 60, 75]) if kind != "HEAVY" else 90
            drv = _shipment(t, rng, sid, fid, kind, add_minutes(now, -15), unload, prio)
            t.run("""INSERT INTO eta_updates (eta_update_id, shipment_id, source_type, reported_by_driver_id,
                     declared_eta_ts, confidence_code, delay_reason_code, created_at)
                     VALUES (:e, :s, 'DRIVER_DECLARED', :d, :eta, :c, 'TRAFFIC', :at)""",
                  {"e": f"ETAK{sid[-4:]}", "s": sid, "d": drv, "eta": eta, "c": rng.choice(["HIGH", "HIGH", "MEDIUM", "LOW"]),
                   "at": add_minutes(now, rng.randint(0, 29))})
            reqs.append({"shipment_id": sid, "requested_at": add_minutes(now, rng.randint(0, 29)), "facility_id": fid})
    return reqs


def eta_history(rng: random.Random, n: int = 3000) -> list[dict]:
    """Synthetic past trips. Slip probability rises with distance, night/peak hours, monsoon, carrier, and with
    vague wording (LOW confidence); the generating weights are stated so the model's learnt weights can be checked."""
    rows = []
    for _ in range(n):
        dist = rng.uniform(40, 650)
        hour = rng.randint(0, 23)
        conf = rng.choices(["HIGH", "MEDIUM", "LOW"], weights=[5, 3, 2])[0]
        carrier = rng.choice(["CAR001", "CAR002", "CAR003", "CAR004"])
        monsoon = int(rng.random() < 0.3)
        reason = rng.choice(["TRAFFIC", "BREAKDOWN", "WEATHER", "LATE_DEPARTURE", "LOADING_DELAY", "NONE"])
        z = (-2.2 + 0.0035 * dist + 0.6 * (hour in (8, 9, 10, 17, 18, 19)) + 0.5 * (hour < 5)
             + {"HIGH": 0.0, "MEDIUM": 0.6, "LOW": 1.3}[conf] + 0.7 * monsoon
             + {"CAR001": 0.0, "CAR002": 0.2, "CAR003": 0.5, "CAR004": -0.2}[carrier]
             + {"BREAKDOWN": 0.9, "WEATHER": 0.6, "TRAFFIC": 0.3}.get(reason, 0.0))
        import math

        p = 1 / (1 + math.exp(-z))
        rows.append({"distance_km": round(dist, 1), "hour": hour, "confidence": conf, "carrier_id": carrier,
                     "monsoon": monsoon, "delay_reason": reason, "slipped_20": int(rng.random() < p)})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spike", type=int, default=35)
    ap.add_argument("--now", default=ts(10, 15))
    ap.add_argument("--history", type=int, default=3000)
    a = ap.parse_args()
    rng = random.Random(42)
    db = DB()
    net = add_network(db, rng)
    reqs = add_spike(db, rng, a.spike, a.now)
    from common.settings import results_dir

    out = results_dir()
    (out / "spike_requests.json").write_text(json.dumps(reqs, indent=2), encoding="utf-8")
    hist = eta_history(rng, a.history)
    path = ROOT / "data" / "synthetic" / "eta_history.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(hist[0]))
        w.writeheader()
        w.writerows(hist)
    print(json.dumps({"network": net, "spike": len(reqs), "eta_history": str(Path(path).relative_to(ROOT))}, indent=2))


if __name__ == "__main__":
    main()
