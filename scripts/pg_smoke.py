"""Call every read path of the console and the driver app, plus a full driver journey, against the current
DATABASE_URL (Postgres in CI, Supabase from your PC). Prints PASS/FAIL per check with the error, exits 1 on any FAIL.

    $env:DATABASE_URL = <Supabase URL>; python -m scripts.pg_smoke            # read paths + journey on a scratch trip
"""
from __future__ import annotations

import sys
import traceback

from common.db import DB
from gateway import service

ADMIN = {"sub": "staff:admin", "role": "admin", "username": "admin", "name": "Admin", "facility_ids": ["*"]}
NEHA = {"sub": "staff:neha", "role": "coordinator", "username": "neha", "name": "Neha", "facility_ids": ["FAC-JAI-01"]}


def main() -> int:
    db = DB()
    results: list[tuple[str, bool, str]] = []

    def check(name, fn):
        try:
            out = fn()
            results.append((name, True, f"{type(out).__name__}{'' if not hasattr(out, '__len__') else f' len={len(out)}'}"))
            return out
        except Exception as e:  # noqa: BLE001
            results.append((name, False, f"{type(e).__name__}: {e}".splitlines()[0][:300]))
            traceback.print_exc(limit=3)
            return None

    for who, c in (("admin", ADMIN), ("neha", NEHA)):
        check(f"{who} overview", lambda c=c: service.overview(db, c))
        check(f"{who} timeline", lambda c=c: service.timeline(db, c, "FAC-JAI-01"))
        check(f"{who} approvals", lambda c=c: service.approvals(db, c))
        check(f"{who} fyi", lambda c=c: service.fyi(db, c))
        tks = check(f"{who} tickets", lambda c=c: service.tickets(db, c))
        if tks:
            check(f"{who} ticket detail", lambda c=c, t=tks[0]: service.ticket(db, c, t["ticket_id"]))
        check(f"{who} alerts", lambda c=c: service.alerts(db, c))
        check(f"{who} conversations", lambda c=c: service.conversations(db, c))
        check(f"{who} turns", lambda c=c: service.turns(db, c))
    check("admin metrics", lambda: service.metrics(db, ADMIN))
    check("admin notifications", lambda: service.notifications(db, ADMIN))
    check("contention tick", lambda: service.contention_tick(db))

    # driver journey on DRV013 / SHP1013 (rules mode; no LLM needed)
    drv = {"sub": "driver:DRV013", "role": "driver", "driver_id": "DRV013", "shipment_id": "SHP1013"}
    check("driver trip", lambda: service.trip(db, drv))
    r = check("driver message", lambda: service.send_message(db, drv, "Running late, reaching 11:20"))
    if r and r.get("offers"):
        h = check("driver hold", lambda: service.tap_hold(db, drv, r["offers"][0]["offer_id"]))
        if h:
            check("driver release", lambda: service.tap_release(db, drv, h["hold"]["hold_id"]))
    check("driver messages", lambda: service.messages(db, drv))
    check("driver events", lambda: service.events(db, drv))
    convs = check("conversations after journey", lambda: service.conversations(db, ADMIN))
    if convs:
        check("conversation detail", lambda: service.conversation(db, ADMIN, convs[0]["session_key"]))

    fails = [r for r in results if not r[1]]
    for name, ok, info in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<32} {info}")
    print(f"\n{len(results) - len(fails)}/{len(results)} passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
