"""Feed realistic traffic through the REAL deployed system: data goes into the live database once, then every
driver action goes through the public API exactly like the web app (sign-in, chat, tap, confirm), and staff decide
approvals through the API. Nothing is called in-process.

1) setup  (once; needs DATABASE_URL = Supabase and AWS credentials for Cognito):
     python -m scripts.live_feed setup --pool <cognito_user_pool_id> --trucks 30
   adds the synthetic 4-facility network (35% pre-booked) + N late trucks with drivers, a random booking code per
   trip, and a Cognito user per new driver. Logins go to var/live_feed_logins.csv (git-ignored).
2) run    (API only; repeatable):
     $env:E2E_STAFF_PASSWORD = "<staff password>"
     python -m scripts.live_feed run --base https://<api> --parallel 5 --approve-share 0.5
   every truck: sign in -> delay message (en / hi / hi-Latn / pa) -> tap first option -> confirm. Then the network shift manager (netops)
   approves part of the pending approvals (the rest stay for the demo). Prints outcomes and latency; with
   PUBLISH_DATABASE_URL set the summary also goes to the console (Metrics -> Testing).
Reset everything later with:  python -m scripts.load_seed   (DATABASE_URL = Supabase)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import secrets
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGINS = ROOT / "var" / "live_feed_logins.csv"
LANG = ["Stuck in traffic near the toll, reaching around {t}. Need a new slot.",
        "टोल के पास जाम है, {t} तक पहुँचूँगा। नया स्लॉट चाहिए।",
        "Toll pe jam hai, {t} tak pahunch jaunga. Naya slot chahiye.",
        "ਟੋਲ ਕੋਲ ਜਾਮ ਹੈ, {t} ਤੱਕ ਪਹੁੰਚਾਂਗਾ। ਨਵਾਂ ਸਲਾਟ ਚਾਹੀਦਾ ਹੈ।"]


def setup(pool: str, trucks: int, region: str) -> None:
    import boto3

    from common.clock import Clock
    from common.db import DB
    from generator.generate import add_network, add_spike
    from scripts.load_seed import CODE_ALPHABET, hash_password
    from scripts.provision_cognito import ensure_user

    db = DB()
    now = Clock(db).now()
    rng = random.Random(int(time.time()))
    if not db.query("SELECT 1 AS x FROM facilities WHERE facility_id = 'FAC-SYN-01'"):
        print("network:", add_network(db, rng, fill=0.35))
    # continue the generator's ID counter after what is already in the DB, so repeated setups never collide
    import generator.generate as gen

    ids = [r["shipment_id"] for r in db.query("SELECT shipment_id FROM shipments WHERE shipment_id LIKE 'SHPS%' "
                                               "OR shipment_id LIKE 'SHPK%'")]
    gen._COUNTER["n"] = max([int(i[4:]) for i in ids if i[4:].isdigit()] or [0])
    reqs = add_spike(db, rng, trucks, now)
    cip = boto3.client("cognito-idp", region_name=region)
    rows = []
    with db.tx() as t:
        for r in reqs:
            s = t.one("""SELECT s.shipment_id, s.order_reference, s.driver_id, d.phone, e.declared_eta_ts
                         FROM shipments s JOIN drivers d ON d.driver_id = s.driver_id
                         JOIN eta_updates e ON e.shipment_id = s.shipment_id WHERE s.shipment_id = :s""",
                      {"s": r["shipment_id"]})
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))  # random: not derivable from the repo
            t.run("""INSERT INTO trip_codes (code, shipment_id, order_reference, driver_id, issued_at)
                     VALUES (:c, :s, :o, :d, :now)""",
                  {"c": code, "s": s["shipment_id"], "o": s["order_reference"], "d": s["driver_id"], "now": now})
            if not t.one("SELECT 1 AS x FROM driver_accounts WHERE driver_id = :d", {"d": s["driver_id"]}):
                t.run("""INSERT INTO driver_accounts (driver_id, phone, preferred_lang, password_hash)
                         VALUES (:d, :p, 'en', :h)""",
                      {"d": s["driver_id"], "p": s["phone"], "h": hash_password(secrets.token_urlsafe(24))})
            sub = ensure_user(cip, pool, s["driver_id"], "driver")
            t.run("UPDATE driver_accounts SET cognito_sub = :s WHERE driver_id = :d", {"s": sub, "d": s["driver_id"]})
            rows.append({"driver_id": s["driver_id"], "code": code, "shipment_id": s["shipment_id"],
                         "facility_id": r["facility_id"], "eta": s["declared_eta_ts"][11:16]})
    LOGINS.parent.mkdir(exist_ok=True)
    new = not LOGINS.exists()
    with open(LOGINS, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        if new:
            w.writeheader()
        w.writerows(rows)
    print(f"added {len(rows)} late trucks with logins -> {LOGINS.relative_to(ROOT)}")


def run(base: str, parallel: int, approve_share: float) -> int:
    from scripts.e2e_live import LAT, call

    trucks = list(csv.DictReader(open(LOGINS, encoding="utf-8")))
    if not trucks:
        raise SystemExit("no logins: run `setup` first")

    def one(i_row):
        i, row = i_row
        st, d, _ = call(base, "POST", "/api/auth/driver/signin", body={"driver_id": row["driver_id"], "booking_code": row["code"]})
        tok = d.get("access_token") if isinstance(d, dict) else None
        if st != 200 or not tok:
            return row["driver_id"], f"signin_failed:{st}", None
        st, d, ms = call(base, "POST", "/api/driver/messages", tok, {"text": LANG[i % 4].format(t=row["eta"])})
        if st != 200:
            return row["driver_id"], f"message_failed:{st}", ms
        offers = d.get("offers", [])
        if not offers:
            return row["driver_id"], "ticket" if d.get("ticket_id") else f"no_offer:{d.get('state')}", ms
        st, h, _ = call(base, "POST", f"/api/driver/offers/{offers[0]['offer_id']}/hold", tok)
        if st != 200:
            return row["driver_id"], f"hold_failed:{st}", ms
        st, c, _ = call(base, "POST", f"/api/driver/holds/{h['hold']['hold_id']}/confirm", tok)
        if st != 200:
            return row["driver_id"], f"confirm_failed:{st}", ms
        return row["driver_id"], "awaiting_approval" if "pending_approval" in c else f"booked_tier{c.get('tier', 0)}", ms

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=parallel) as ex:
        res = list(ex.map(one, enumerate(trucks)))
    wall = time.perf_counter() - t0
    out = Counter(r[1] for r in res)
    for did, o, ms in res:
        print(f"{did:<10} {o:<22} {'' if ms is None else f'{ms / 1000:.1f} s'}")

    decided = 0
    pw = os.environ.get("E2E_STAFF_PASSWORD")
    if pw and approve_share > 0:
        # approvals are an operations job: the network shift manager (every facility), never the admin account
        st, d, _ = call(base, "POST", "/api/auth/staff/login", body={"username": "netops", "password": pw})
        stok = d.get("access_token") if isinstance(d, dict) else None
        if stok:
            st, apps, _ = call(base, "GET", "/api/console/approvals", stok)
            pending = [a for a in (apps if isinstance(apps, list) else []) if a.get("status") == "PENDING"]
            for a in pending[: int(len(pending) * approve_share)]:
                st, _, _ = call(base, "POST", f"/api/console/approvals/{a['approval_id']}/decide", stok,
                                {"decision": "approve", "reason": "live feed: approved by coordinator"})
                decided += st == 200
    msg_ms = sorted(r[2] for r in res if r[2] is not None)
    summary = {"base": base, "trucks": len(trucks), "parallel": parallel, "outcomes": dict(out),
               "no_coordinator": round(sum(v for k, v in out.items() if k.startswith("booked")) / len(trucks), 3),
               "approved_by_staff_via_api": decided, "wall_s": round(wall, 1),
               "message_s": {"p50": round(msg_ms[len(msg_ms) // 2] / 1000, 1) if msg_ms else None,
                             "p95": round(msg_ms[int(0.95 * (len(msg_ms) - 1))] / 1000, 1) if msg_ms else None},
               "api_calls": len(LAT)}
    print("\n" + json.dumps(summary, indent=1, ensure_ascii=False))
    from common.publish import publish

    ok = sum(v for k, v in out.items() if k.startswith(("booked", "awaiting", "ticket")))
    publish("live_feed", f"{len(trucks)} trucks x{parallel} via API", summary, passed=ok, total=len(trucks))
    return 0 if ok == len(trucks) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--pool", required=True)
    s.add_argument("--trucks", type=int, default=30)
    s.add_argument("--region", default=os.environ.get("AWS_REGION") or "ap-south-1")
    r = sub.add_parser("run")
    r.add_argument("--base", required=True)
    r.add_argument("--parallel", type=int, default=5)
    r.add_argument("--approve-share", type=float, default=0.5)
    a = ap.parse_args()
    if a.cmd == "setup":
        setup(a.pool, a.trucks, a.region)
        return 0
    return run(a.base, a.parallel, a.approve_share)


if __name__ == "__main__":
    sys.exit(main())
