"""Test runs uploaded from the console: a CSV of driver cases, each pushed through the real pipeline (agent via
agent_client -> AgentCore or in-process, capacity engine, live database), exactly like a driver's chat + taps.

Columns: type,driver_id,shipment_id,facility_id,eta,priority,dock_type,unload_min,message,action,expect
  type=existing  -> driver_id + shipment_id of a live trip
  type=synthetic -> a new test truck at facility_id arriving at eta (HH:MM); {eta} in message is filled in
  action: book (tap first option + confirm, default) | hold (tap only, then release) | ask (message only)
  expect (optional): booked | approval | ticket | <agent branch, e.g. ack, clarify, status> | any
  location (optional): a place key from config/places.yaml (e.g. vashi_toll) or "lat;lon": after the message the
    truck shares that location once, the route ETA is computed, and the options shown after it are the ones used
On Lambda the run continues in the background (async self-invoke, ~20 s per slice); locally in a thread.
"""
from __future__ import annotations

import csv
import io
import json
import os
import threading
import time
import uuid

from common.clock import add_minutes
from common.db import DB

COLS = ["type", "driver_id", "shipment_id", "facility_id", "eta", "priority", "dock_type", "unload_min", "message",
        "action", "expect", "location"]
MAX_ROWS = 100
SLICE_S = 20


class BadFile(ValueError):
    pass


def parse(text: str) -> list[dict]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise BadFile("the file has no rows")
    missing = [c for c in ("type", "message") if c not in rows[0]]
    if missing:
        raise BadFile(f"missing columns: {missing}; expected {','.join(COLS)}")
    if len(rows) > MAX_ROWS:
        raise BadFile(f"at most {MAX_ROWS} rows per run")
    out = []
    for i, r in enumerate(rows, 1):
        r = {k: (r.get(k) or "").strip() for k in COLS}
        if r["type"] not in ("existing", "synthetic"):
            raise BadFile(f"row {i}: type must be existing or synthetic")
        if r["type"] == "existing" and not (r["driver_id"] and r["shipment_id"]):
            raise BadFile(f"row {i}: existing rows need driver_id and shipment_id")
        if r["type"] == "synthetic" and not (r["facility_id"] and len(r["eta"]) == 5 and r["eta"][2] == ":"):
            raise BadFile(f"row {i}: synthetic rows need facility_id and eta as HH:MM")
        if not r["message"] or len(r["message"]) > 1000:
            raise BadFile(f"row {i}: message must be 1-1000 characters")
        r["action"] = r["action"] or "book"
        out.append(r)
    return out


def create(db: DB, c: dict, file_name: str, text: str, start: bool = True) -> dict:
    from gateway.service import now_of

    rows = parse(text)
    _ensure_networks(db, rows)
    rid = f"TR-{uuid.uuid4().hex[:8]}"
    with db.tx() as t:
        t.run("""INSERT INTO test_runs (run_id, created_by, at, file_name, status, rows_total)
                 VALUES (:r, :u, :at, :f, 'QUEUED', :n)""",
              {"r": rid, "u": c.get("username") or c.get("sub"), "at": now_of(db), "f": file_name[:120], "n": len(rows)})
        for i, r in enumerate(rows, 1):
            t.run("INSERT INTO test_run_rows (run_id, row_no, input, expected) VALUES (:r, :i, :j, :e)",
                  {"r": rid, "i": i, "j": json.dumps(r, ensure_ascii=False), "e": r["expect"] or None})
    if start:
        _continue(rid)
    return get(db, rid)


def _ensure_networks(db: DB, rows: list[dict]) -> None:
    """Synthetic rows may target the Mumbai or the 4-city test network: create it on first use."""
    import random

    from generator.generate import MUMBAI_FACILITIES, SYN_FACILITIES, add_network

    want = {r["facility_id"] for r in rows if r["type"] == "synthetic"}
    for fac_list in (MUMBAI_FACILITIES, SYN_FACILITIES):
        if want & {f[0] for f in fac_list}:
            add_network(db, random.Random(11), fill=0.35, facilities=fac_list)
    known = {r["facility_id"] for r in db.query("SELECT facility_id FROM facilities")}
    bad = sorted(want - known)
    if bad:
        raise BadFile(f"unknown facility_id {bad}")


def place(loc: str) -> tuple[float, float, str]:
    from common.config import load

    if ";" in loc:
        a, b = loc.split(";", 1)
        return float(a), float(b), loc
    p = load("places").get(loc)
    if not p:
        raise BadFile(f"unknown location {loc!r}: use a key from config/places.yaml or lat;lon")
    return float(p["lat"]), float(p["lon"]), p["name"]


def _continue(rid: str) -> None:
    fn = os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
    if fn:
        import boto3

        boto3.client("lambda").invoke(FunctionName=fn, InvocationType="Event",
                                      Payload=json.dumps({"job": "test_run", "run_id": rid}).encode())
    else:
        threading.Thread(target=process, args=(DB(), rid), daemon=True).start()


def _synthetic(db: DB, rid: str, n: int, r: dict, now: str) -> tuple[str, str]:
    sid, did, veh = f"SHPT{rid[3:7].upper()}{n:02d}", f"DRVT{rid[3:7].upper()}{n:02d}", f"VEHT{rid[3:7].upper()}{n:02d}"
    kind = (r["dock_type"] or "STANDARD").upper()
    eta = now[:11] + r["eta"] + ":00" + now[19:]
    with db.tx() as t:
        t.run("""INSERT INTO drivers (driver_id, carrier_id, driver_name, phone, licence_number, home_base_city, driver_status)
                 VALUES (:d, 'CAR001', :nm, :p, :l, 'Test', 'ACTIVE')""",
              {"d": did, "nm": f"Test Driver {n}", "p": f"+91-90000{n:05d}", "l": f"TST{rid[3:7]}{n}"})
        t.run("""INSERT INTO vehicles (vehicle_id, carrier_id, vehicle_type_code, registration_number, capacity_kg,
                 refrigeration_capable, active_flag) VALUES (:v, 'CAR001', :vt, :reg, 32000, :rf, 1)""",
              {"v": veh, "vt": {"HEAVY": "HEAVY_40", "REEFER": "REEFER_32"}.get(kind, "32FT_SXL"),
               "reg": f"RJ00TS{n:04d}", "rf": int(kind == "REEFER")})
        t.run("""INSERT INTO shipments (shipment_id, order_reference, carrier_id, driver_id, vehicle_id, origin_name,
                 origin_city, destination_facility_id, customer_name, product_category, load_weight_kg, pallet_count,
                 required_dock_type, temperature_control_required, priority_code, planned_departure_ts, original_eta_ts,
                 latest_eta_ts, expected_unload_min, current_status, created_at, updated_at)
                 VALUES (:s, :o, 'CAR001', :d, :v, 'Test origin', 'Test', :f, 'Test customer', 'FMCG', :w, 20, :k, :tc,
                         :p, :dep, :eta, :eta, :u, 'IN_TRANSIT', :now, :now)""",
              {"s": sid, "o": f"ORD-TEST-{sid}", "d": did, "v": veh, "f": r["facility_id"],
               "w": 28000 if kind == "HEAVY" else 12000, "k": kind, "tc": int(kind == "REEFER"),
               "p": (r["priority"] or "NORMAL").upper(), "dep": add_minutes(eta, -240), "eta": eta,
               "u": int(r["unload_min"] or 45), "now": now})
    return did, sid


def _row(db: DB, rid: str, n: int, r: dict, now: str) -> dict:
    from gateway import agent_client, service

    did, sid = (r["driver_id"], r["shipment_id"]) if r["type"] == "existing" else _synthetic(db, rid, n, r, now)
    c = {"driver_id": did, "shipment_id": sid, "role": "driver", "sub": f"driver:{did}"}
    text = r["message"].replace("{eta}", r["eta"])
    t0 = time.perf_counter()
    res = agent_client.run(db, did, sid, text, now, message_id=f"{rid}-{n}")
    ms = (time.perf_counter() - t0) * 1000
    outcome, detail = res.get("branch"), (res.get("reply") or "")[:200]
    cf = res.get("confidence")
    why = "; ".join(x["why"] for x in cf["reasons"]) if cf else ""
    conf = f"confidence {cf['score']} ({cf['band']}: {why or 'no doubts'}) | " if cf else ""
    offers = res.get("offers") or []
    if r.get("location") and offers and not res.get("ticket_id"):
        from datetime import UTC, datetime

        lat, lon, name = place(r["location"])
        loc = service.share_location(db, c, {"status": "ok", "lat": lat, "lon": lon, "accuracy_m": 30,
                                             "captured_at": datetime.now(UTC).isoformat()})
        li = loc["location"]
        detail = (f"from {name}: {li['distance_km']} km, route ETA {(li['route_eta'] or '')[11:16]} ({li['provider']}) | "
                  + detail)
        offers = loc["offers"]
        if not offers:
            outcome = "ticket"
    if res.get("ticket_id"):
        outcome = "ticket"
    elif offers and r["action"] in ("book", "hold"):
        h = service.tap_hold(db, c, offers[0]["offer_id"])
        if r["action"] == "hold":
            service.tap_release(db, c, h["hold"]["hold_id"])
            outcome = "held_and_released"
        else:
            done = service.tap_confirm(db, c, h["hold"]["hold_id"])
            outcome = "awaiting_approval" if "pending_approval" in done else f"booked_tier{done.get('tier', 0)}"
            detail = f"{h['hold']['dock_code']} {h['hold']['start'][11:16]} | {detail}"
    return {"shipment_id": sid, "outcome": outcome, "detail": (conf + detail)[:300], "ms": round(ms)}


def _passed(expect: str | None, outcome: str) -> int | None:
    if not expect or expect == "any":
        return None
    return int({"booked": outcome.startswith("booked"), "approval": outcome == "awaiting_approval",
                "ticket": outcome == "ticket"}.get(expect, outcome == expect))


def process(db: DB, rid: str) -> dict:
    from gateway.service import now_of

    t_start = time.perf_counter()
    now = now_of(db)
    with db.tx() as t:
        t.run("UPDATE test_runs SET status = 'RUNNING' WHERE run_id = :r AND status IN ('QUEUED', 'RUNNING')", {"r": rid})
    todo = db.query("SELECT row_no, input, expected FROM test_run_rows WHERE run_id = :r AND outcome IS NULL ORDER BY row_no",
                    {"r": rid})
    for row in todo:
        if time.perf_counter() - t_start > SLICE_S:
            _continue(rid)  # next slice in a fresh invocation (Lambda timeout), same run
            return get(db, rid)
        try:
            out = _row(db, rid, row["row_no"], json.loads(row["input"]), now)
        except Exception as e:  # noqa: BLE001 - one bad row is a result, not a failed run
            out = {"shipment_id": None, "outcome": f"error:{type(e).__name__}", "detail": str(e)[:200], "ms": None}
        with db.tx() as t:
            t.run("""UPDATE test_run_rows SET shipment_id = :s, outcome = :o, detail = :d, ms = :ms, passed = :p
                     WHERE run_id = :r AND row_no = :n""",
                  {**out, "s": out["shipment_id"], "o": out["outcome"], "d": out["detail"],
                   "p": _passed(row["expected"], out["outcome"]), "r": rid, "n": row["row_no"]})
            t.run("UPDATE test_runs SET rows_done = rows_done + 1 WHERE run_id = :r", {"r": rid})
    rows = db.query("SELECT outcome, passed, ms FROM test_run_rows WHERE run_id = :r", {"r": rid})
    counts: dict[str, int] = {}
    for r in rows:
        k = (r["outcome"] or "pending").split(":")[0]
        counts[k] = counts.get(k, 0) + 1
    checked = [r for r in rows if r["passed"] is not None]
    ms = sorted(r["ms"] for r in rows if r["ms"] is not None)
    summary = {"outcomes": counts, "expectations_met": f"{sum(r['passed'] for r in checked)}/{len(checked)}",
               "no_coordinator": round(sum(v for k, v in counts.items() if k.startswith("booked")) / len(rows), 3),
               "turn_ms_p50": ms[len(ms) // 2] if ms else None, "turn_ms_max": ms[-1] if ms else None}
    with db.tx() as t:
        t.run("UPDATE test_runs SET status = 'DONE', summary = :s WHERE run_id = :r",
              {"s": json.dumps(summary, ensure_ascii=False), "r": rid})
        t.run("""INSERT INTO eval_runs (run_id, kind, label, at, version, passed, total, summary)
                 VALUES (:id, 'portal_test', :l, :at, :v, :p, :n, :s)""",
              {"id": f"EVR-{rid}", "l": f"uploaded test run {rid}", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "v": (os.environ.get("APP_VERSION") or "")[:12] or None, "p": sum(r["passed"] or 0 for r in checked),
               "n": len(checked), "s": json.dumps(summary, ensure_ascii=False)})
    return get(db, rid)


def get(db: DB, rid: str) -> dict:
    run = db.query("SELECT * FROM test_runs WHERE run_id = :r", {"r": rid})
    if not run:
        raise KeyError(rid)
    rows = db.query("SELECT * FROM test_run_rows WHERE run_id = :r ORDER BY row_no", {"r": rid})
    return {**run[0], "summary": json.loads(run[0]["summary"] or "null"),
            "rows": [{**r, "input": json.loads(r["input"])} for r in rows]}


def list_runs(db: DB) -> list[dict]:
    rows = db.query("SELECT * FROM test_runs ORDER BY at DESC, run_id DESC")
    return [{**r, "summary": json.loads(r["summary"] or "null")} for r in rows[:30]]
