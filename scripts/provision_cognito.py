"""Create the demo drivers and staff in Cognito (admin only; no self sign-up) and store their Cognito sub.

    $env:AWS_PROFILE = "docksaarthi-tf"
    $env:DATABASE_URL = <Supabase URL from .env.cloud>
    python -m scripts.provision_cognito --pool ap-south-1_XXXX          # idempotent; safe to re-run

Cognito never sees a usable password: each user gets a long random one that nobody knows (Cognito needs one to mark
the account CONFIRMED). People sign in through the gateway (driver ID + booking code, or SMS OTP / password; staff
password), which then hands them into Cognito with a single-use nonce (gateway/auth.py, gateway/cognito_triggers.py).
"""
from __future__ import annotations

import argparse
import json
import secrets
import string

import boto3

from common.db import DB


def _random_password() -> str:
    # meets the pool policy (12+, upper, lower, digit, symbol); never stored or shown
    core = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(40))
    return core + "aA1!"


def ensure_user(cip, pool: str, username: str, group: str, phone: str | None) -> str:
    attrs = [{"Name": "phone_number", "Value": phone}] if phone and phone.startswith("+") else []
    try:
        cip.admin_create_user(UserPoolId=pool, Username=username, MessageAction="SUPPRESS", UserAttributes=attrs)
        created = True
    except cip.exceptions.UsernameExistsException:
        created = False
    cip.admin_set_user_password(UserPoolId=pool, Username=username, Password=_random_password(), Permanent=True)
    cip.admin_add_user_to_group(UserPoolId=pool, Username=username, GroupName=group)
    sub = next(a["Value"] for a in cip.admin_get_user(UserPoolId=pool, Username=username)["UserAttributes"]
               if a["Name"] == "sub")
    print(f"{'created' if created else 'exists '}  {username:<14} group={group}")
    return sub


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", required=True, help="Cognito user pool id (terraform output cognito_user_pool_id)")
    ap.add_argument("--region", default="ap-south-1")
    a = ap.parse_args()
    cip = boto3.client("cognito-idp", region_name=a.region)
    db = DB()
    drivers = db.query("SELECT driver_id, phone FROM driver_accounts WHERE active = 1 ORDER BY driver_id")
    staff = db.query("SELECT username, role, phone FROM staff_accounts WHERE active = 1 ORDER BY username")
    with db.tx() as t:
        for d in drivers:
            sub = ensure_user(cip, a.pool, d["driver_id"], "driver", d["phone"])
            t.run("UPDATE driver_accounts SET cognito_sub = :s WHERE driver_id = :d", {"s": sub, "d": d["driver_id"]})
        for s in staff:
            sub = ensure_user(cip, a.pool, s["username"], s["role"], s["phone"])
            t.run("UPDATE staff_accounts SET cognito_sub = :s WHERE username = :u", {"s": sub, "u": s["username"]})
    print(json.dumps({"drivers": len(drivers), "staff": len(staff)}))


if __name__ == "__main__":
    main()
