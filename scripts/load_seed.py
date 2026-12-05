"""Build the working database from the supplied SetuHaul snapshot (unchanged) + DockSaarthi migrations.

Steps: seed SQL → migrations → scenario clock → facility config → D4 lane regrid → claims for the seed's
active bookings (overruns spill into the next slot or raise a conflict alert) → trip codes (seed 42) →
driver/staff accounts (local dev passwords from env, hashed) → data audit.

    python -m scripts.load_seed            # SQLite at var/docksaarthi.db (DATABASE_URL overrides)
    python -m scripts.load_seed --reset    # drop and rebuild
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import secrets
from pathlib import Path

from capacity import alerts, repo
from capacity.engine import _claim
from common.clock import add_minutes
from common.db import DB, IntegrityError
from common.logs import get_logger
from common.settings import ROOT, get_settings

log = get_logger("load_seed")
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L look-alikes
LANE_DOCK = "DOCK-JAI-D4"
PREFERRED_LANG = {"DRV005": "pa", "DRV011": "hi", "DRV013": "hi", "DRV014": "hi-Latn", "DRV006": "hi-Latn",
                  "DRV003": "hi", "DRV008": "hi", "DRV015": "hi-Latn", "DRV012": "en", "DRV007": "en"}


def hash_password(pw: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    _, salt, dk = stored.split("$")
    return secrets.compare_digest(hash_password(pw, bytes.fromhex(salt)).split("$")[2], dk)


_FK = re.compile(r"^\s*FOREIGN KEY\s*\(([^)]+)\)\s*REFERENCES\s+(\w+)\s*\(([^)]+)\)([^,\n]*),?\s*$", re.M)


def _pg_dialect(sql: str) -> str:
    """The snapshot is a SQLite .dump: tables are created alphabetically with their foreign keys inline and INSERTs
    interleaved, so on Postgres a table can reference one that does not exist yet. Create every table without its
    FOREIGN KEY clauses, load the rows, then add the foreign keys at the end (Postgres validates them then)."""
    sql = sql.replace("BEGIN TRANSACTION;", "BEGIN;")
    sql = re.sub(r"PRAGMA[^;]*;", "", sql)
    fks: list[str] = []

    def strip(block: re.Match) -> str:
        table, body = block.group(1), block.group(2)
        for n, m in enumerate(_FK.finditer(body), 1):
            fks.append(f"ALTER TABLE {table} ADD CONSTRAINT fk_{table}_{n} FOREIGN KEY ({m.group(1)}) "
                       f"REFERENCES {m.group(2)} ({m.group(3)}){m.group(4).rstrip()};")
        body = _FK.sub("", body)
        body = re.sub(r",\s*\Z", "\n", body.rstrip()) + "\n"   # no trailing comma before ")"
        return f"CREATE TABLE {table} ({body});"

    sql = re.sub(r"CREATE TABLE (\w+) \((.*?)\n\);", strip, sql, flags=re.S)
    tail = "\n".join(fks) + "\n"
    i = sql.rfind("COMMIT;")
    return sql[:i] + tail + sql[i:] if i >= 0 else sql + tail


SNAPSHOT_DAY = "2026-08-04"
_ISO_DAY = re.compile(r"(?<![\d-])(20\d\d-\d\d-\d\d)(?!\d)")


def shift_days(sql: str, days: int) -> str:
    """Move every calendar date in the snapshot by whole days (times of day stay as they are), so the same operating
    day can be loaded onto a real date. Order references like ORD-260804-006 are labels and are left alone."""
    if not days:
        return sql
    from datetime import date, timedelta

    return _ISO_DAY.sub(lambda m: (date.fromisoformat(m.group(1)) + timedelta(days=days)).isoformat(), sql)


def build(db: DB, reset: bool = False, now: str | None = None, day: str | None = None, clock: str = "pinned") -> dict:
    """Load the snapshot. `day` (YYYY-MM-DD) moves the whole operating day onto that date; `clock='real'` makes the
    system follow wall-clock time afterwards (production), instead of the pinned 10:15 snapshot time (tests)."""
    from datetime import date

    st = get_settings()
    shift = (date.fromisoformat(day) - date.fromisoformat(SNAPSHOT_DAY)).days if day else 0
    now = now or (f"{day}{st.scenario_now[10:]}" if day else st.scenario_now)
    if reset and db.kind == "sqlite":
        path = Path(db.url.split("sqlite:///", 1)[1])
        for suffix in ("", "-wal", "-shm"):
            Path(str(path) + suffix).unlink(missing_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
    kept_mfa: list[dict] = []
    if reset and db.kind != "sqlite":
        # a reset must not break the admin's working authenticator app entry: keep the confirmed set-up
        try:
            kept_mfa = db.query("SELECT username, secret, created_at, last_step FROM admin_mfa")
        except Exception:  # noqa: BLE001 - first install: no table yet
            kept_mfa = []
        db.executescript("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")
    seed = shift_days((st.data_dir / "setuhaul_schema_and_seed.sql").read_text(encoding="utf-8"), shift)
    # the snapshot is a .dump (INSERTs interleaved with CREATEs), so load it with FK checks off, then verify
    db.executescript("PRAGMA foreign_keys = OFF;\n" + seed if db.kind == "sqlite" else _pg_dialect(seed))
    if db.kind == "sqlite":
        bad = db.query("PRAGMA foreign_key_check")
        if bad:
            raise RuntimeError(f"seed has foreign-key violations: {bad[:5]}")
    for mig in sorted((ROOT / "db" / "migrations").glob("*.sql")):
        db.executescript(mig.read_text(encoding="utf-8"))
    summary: dict = {}
    with db.tx() as t:
        t.run("INSERT INTO scenario_clock (id, mode, pinned_at, offset_s) VALUES (1, :m, :p, 0)",
              {"m": "real" if clock == "real" else "pinned", "p": now})
        for f in t.all("SELECT facility_id FROM facilities"):
            t.run("INSERT INTO facility_config (facility_id, lane_dock_id) VALUES (:f, :lane)",
                  {"f": f["facility_id"], "lane": LANE_DOCK if f["facility_id"] == "FAC-JAI-01" else None})
        summary["regrid"] = regrid_lane(t, now)
        summary["claims"] = claim_seed_bookings(t, now)
        summary["trip_codes"] = issue_trip_codes(t, now)
        summary["accounts"] = create_accounts(t)
        if os.getenv("ADMIN_TOTP_SECRET"):  # keep the admin's authenticator entry across resets (scripts/admin_mfa.py)
            t.run("INSERT INTO admin_mfa (username, secret, created_at, last_step) VALUES ('admin', :s, :now, 0)",
                  {"s": os.environ["ADMIN_TOTP_SECRET"].strip().replace(" ", "").upper(), "now": now})
            summary["admin_mfa"] = "set from ADMIN_TOTP_SECRET"
        elif kept_mfa:
            for m in kept_mfa:
                t.run("""INSERT INTO admin_mfa (username, secret, created_at, last_step)
                         VALUES (:u, :s, :c, :l)""", {"u": m["username"], "s": m["secret"], "c": m["created_at"],
                                                     "l": m["last_step"]})
            summary["admin_mfa"] = "kept the existing authenticator set-up"
        summary["alerts"] = len(alerts.run_audit(t, now))
        t.run("INSERT INTO settings_flags (name, value) VALUES ('killswitch', 'off')")
        if clock == "real":  # slots for the coming days, so bookings keep working after the snapshot day
            from capacity import calendar

            summary["calendar_slots"] = calendar.ensure_slots(t, now)
    log.info("seed loaded", extra={"summary": summary})
    return summary


def regrid_lane(t, now: str) -> dict:
    """D4 becomes the long-load lane (ADR-014): from 12:00, a 30-min buffer slot (absorbs the seed's SHP1009 overrun
    without wasting a lane slot), then 90-min slots 12:30–21:30. The old 60-min slots are CLOSED, not deleted."""
    old = t.all("""SELECT slot_id FROM appointment_slots WHERE dock_id = :d AND slot_start_ts >= :from
                   AND slot_status = 'OPEN'""", {"d": LANE_DOCK, "from": repo.day_time(now, "12:00")})
    live = t.all(f"""SELECT a.slot_id FROM appointments a WHERE a.appointment_status IN {repo.ACTIVE_APPT!r}
                     AND a.slot_id IN (SELECT slot_id FROM appointment_slots WHERE dock_id = :d
                     AND slot_start_ts >= :from)""", {"d": LANE_DOCK, "from": repo.day_time(now, "12:00")})
    if live:
        raise RuntimeError(f"lane regrid would orphan live bookings: {live}")
    for r in old:
        t.run("UPDATE appointment_slots SET slot_status = 'CLOSED', block_reason = :r WHERE slot_id = :s",
              {"s": r["slot_id"], "r": "Regridded: D4 long-load lane (DockSaarthi ADR-014)"})
    starts = [("12:00", 30)] + [(None, 90)] * 6
    t0 = repo.day_time(now, "12:00")
    created = []
    for i, (_, length) in enumerate(starts, start=1):
        sid = f"SLOT-JAI-D4L-{i:02d}"
        end = add_minutes(t0, length)
        t.run("""INSERT INTO appointment_slots (slot_id, facility_id, dock_id, slot_start_ts, slot_end_ts, slot_status,
                 block_reason, created_at) VALUES (:s, 'FAC-JAI-01', :d, :a, :b, 'OPEN', NULL, :now)""",
              {"s": sid, "d": LANE_DOCK, "a": t0, "b": end, "now": now})
        created.append((sid, t0[11:16], end[11:16]))
        t0 = end
    return {"closed": len(old), "created": created}


def claim_seed_bookings(t, now: str) -> dict:
    """Claims for every active seed booking. If unload + changeover overruns the slot, also claim the next slot
    on that dock (CONSECUTIVE); if that slot is taken, raise OVERRUN_CONFLICT (legacy conflict on the Gantt)."""
    rows = t.all(f"""SELECT a.appointment_id, a.shipment_id, a.slot_id, sl.dock_id, sl.slot_start_ts, sl.slot_end_ts,
                            s.expected_unload_min, s.destination_facility_id AS fac
                     FROM appointments a JOIN appointment_slots sl ON sl.slot_id = a.slot_id
                     JOIN shipments s ON s.shipment_id = a.shipment_id
                     WHERE a.is_current = 1 AND a.appointment_status IN {repo.ACTIVE_APPT!r}
                     ORDER BY sl.slot_start_ts""")
    plan = []
    for r in rows:
        fac = repo.facility(t, r["fac"])
        start = r["slot_start_ts"]
        tail = add_minutes(start, int(r["expected_unload_min"]) + int(fac["changeover_min"]))
        plan.append((r, start, tail))
        _claim(t, [r["slot_id"]], "APPOINTMENT", r["appointment_id"], r["shipment_id"], start, tail, now)
    spill, conflicts = 0, []
    for r, start, tail in plan:
        unload_end = add_minutes(start, int(r["expected_unload_min"]))
        if unload_end <= r["slot_end_ts"]:
            continue  # only the changeover spills: later starts on this dock are pushed past the tail (no claim)
        nxt = t.one("""SELECT slot_id, slot_status, slot_start_ts FROM appointment_slots
                       WHERE dock_id = :d AND slot_start_ts = :e""", {"d": r["dock_id"], "e": r["slot_end_ts"]})
        if nxt and nxt["slot_status"] == "OPEN":
            try:
                _claim(t, [nxt["slot_id"]], "APPOINTMENT", r["appointment_id"], r["shipment_id"], start, tail, now)
                t.run("UPDATE slot_claims SET claim_kind = 'CONSECUTIVE' WHERE holder_id = :h",
                      {"h": r["appointment_id"]})
                spill += 1
                continue
            except IntegrityError:
                pass
        conflicts.append(r["appointment_id"])
        ent = json.dumps([r["appointment_id"], nxt["slot_id"] if nxt else None])
        t.run("""INSERT INTO data_alerts (alert_id, code, severity, facility_id, entities, detail, action, status, detected_at)
                 VALUES (:id, 'OVERRUN_CONFLICT', 'HIGH', :f, :e, :d, :a, 'OPEN', :now)""",
              {"id": f"DAL-OVR-{r['appointment_id']}", "f": r["fac"], "e": ent,
               "d": f"{r['shipment_id']} unload runs to {unload_end[11:16]} into a slot that is already booked or blocked",
               "a": "The next truck on this dock starts after the overrun tail; shown as a legacy conflict.",
               "now": now})
    return {"claimed": len(plan), "spill_claimed": spill, "conflicts": conflicts}


def issue_trip_codes(t, now: str) -> int:
    rng = random.Random(42)
    n = 0
    for s in t.all("SELECT shipment_id, order_reference, driver_id, current_status FROM shipments ORDER BY shipment_id"):
        code = "".join(rng.choice(CODE_ALPHABET) for _ in range(6))
        revoked = now if s["current_status"] in repo.TERMINAL_SHIPMENT else None
        t.run("""INSERT INTO trip_codes (code, shipment_id, order_reference, driver_id, issued_at, revoked_at)
                 VALUES (:c, :s, :o, :d, :now, :rev)""",
              {"c": code, "s": s["shipment_id"], "o": s["order_reference"], "d": s["driver_id"], "now": now,
               "rev": revoked})
        n += 1
    return n


def create_accounts(t) -> dict:
    """Local/demo accounts. Passwords come from env (dummy defaults); only hashes are stored, never committed."""
    drv_pw = os.getenv("LOCAL_DRIVER_PASSWORD", "change-me-driver")
    staff_pw = os.getenv("LOCAL_STAFF_PASSWORD", "change-me-staff")
    demo_phone = os.getenv("LOCAL_DEMO_PHONE", "7889047450")
    drv_hash, staff_hash = hash_password(drv_pw), hash_password(staff_pw)
    # the admin has its own password (LOCAL_ADMIN_PASSWORD), so a coordinator never knows the admin's password
    admin_pw = os.getenv("LOCAL_ADMIN_PASSWORD")
    admin_hash = hash_password(admin_pw) if admin_pw else staff_hash
    n = 0
    for d in t.all("SELECT driver_id FROM drivers"):
        t.run("""INSERT INTO driver_accounts (driver_id, phone, preferred_lang, password_hash)
                 VALUES (:d, :p, :l, :h)""",
              {"d": d["driver_id"], "p": demo_phone, "l": PREFERRED_LANG.get(d["driver_id"], "en"), "h": drv_hash})
        n += 1
    staff = [("neha", "CON001", "Neha Bansal", "coordinator", ["FAC-JAI-01"], demo_phone),
             ("anita", "CON003", "Anita Joshi", "shift_manager", ["FAC-JAI-01"], demo_phone),
             ("rohit", "CON004", "Rohit Arora", "coordinator", ["FAC-GGN-01"], demo_phone),
             # network operations shift manager: approvals across every facility (incl. the synthetic network)
             ("netops", None, "Network Operations", "shift_manager", ["*"], demo_phone),
             ("admin", None, "DockSaarthi Admin", "admin", ["*"], demo_phone)]
    for u, cid, name, role, facs, phone in staff:
        t.run("""INSERT INTO staff_accounts (username, contact_id, display_name, role, facility_ids, phone, password_hash)
                 VALUES (:u, :c, :n, :r, :f, :p, :h)""",
              {"u": u, "c": cid, "n": name, "r": role, "f": json.dumps(facs), "p": phone,
               "h": admin_hash if role == "admin" else staff_hash})
    return {"drivers": n, "staff": len(staff)}


def demo_logins(db: DB) -> str:
    """The local demo accounts (dummy passwords from env; booking codes from this database)."""
    rows = db.query("""SELECT c.driver_id, c.shipment_id, c.code, s.current_status, s.priority_code
                       FROM trip_codes c JOIN shipments s ON s.shipment_id = c.shipment_id
                       WHERE c.revoked_at IS NULL AND s.current_status IN ('IN_TRANSIT', 'WAITING', 'ASSIGNED')
                       ORDER BY c.driver_id, c.shipment_id""")
    lines = ["", "Demo logins (local database)", "  Driver app  /driver : driver ID + booking code",
             *[f"    {r['driver_id']}  {r['code']}   ({r['shipment_id']}, {r['current_status'].lower()}, "
               f"{r['priority_code'].lower()})" for r in rows],
             f"  Console /console : neha (coordinator, Jaipur), rohit (coordinator, Gurugram), anita (shift manager),"
             f" admin  -  password {os.getenv('LOCAL_STAFF_PASSWORD', 'change-me-staff')}", ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", default=True)
    ap.add_argument("--now", default=None)
    ap.add_argument("--date", default=None, help="move the snapshot's operating day onto this date (YYYY-MM-DD)")
    ap.add_argument("--clock", choices=["pinned", "real"], default="pinned",
                    help="real = follow wall-clock time after loading (production); pinned = 10:15 snapshot (tests)")
    ap.add_argument("--quiet", action="store_true", help="print only the demo logins")
    a = ap.parse_args()
    db = DB()
    s = build(db, reset=a.reset, now=a.now, day=a.date, clock=a.clock)
    if not a.quiet:
        print(json.dumps(s, indent=2))
    if os.getenv("APP_ENV", "local") == "local":
        print(demo_logins(db))


if __name__ == "__main__":
    main()
