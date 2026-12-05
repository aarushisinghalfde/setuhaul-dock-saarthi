"""Set up the admin's authenticator-app second factor (needed to sign in at /admin).

    $env:DATABASE_URL = <db url>; python -m scripts.admin_mfa                 # uses ADMIN_TOTP_SECRET if set, else makes one
    python -m scripts.admin_mfa --rotate                                      # new secret (re-add it to the app)

Prints the setup key and an otpauth:// link once: add it to Google/Microsoft Authenticator, and keep the key in
.env.sunlit as ADMIN_TOTP_SECRET so a database reset keeps the same app entry. Never commit it.
"""
from __future__ import annotations

import argparse
import os

from common.db import DB
from common.totp import new_secret, otpauth_uri


def enroll(db: DB, username: str = "admin", secret: str | None = None, now: str = "") -> str:
    secret = (secret or "").strip().replace(" ", "").upper() or new_secret()
    with db.tx() as t:
        t.run("DELETE FROM admin_mfa WHERE username = :u", {"u": username})
        t.run("INSERT INTO admin_mfa (username, secret, created_at, last_step) VALUES (:u, :s, :now, 0)",
              {"u": username, "s": secret, "now": now or "setup"})
    return secret


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", default="admin")
    ap.add_argument("--rotate", action="store_true", help="ignore ADMIN_TOTP_SECRET and make a new secret")
    a = ap.parse_args()
    from common.clock import real_now

    secret = enroll(DB(), a.username, None if a.rotate else os.environ.get("ADMIN_TOTP_SECRET"), real_now())
    if a.rotate or not os.environ.get("ADMIN_TOTP_SECRET"):
        print("Add this to your authenticator app (and to .env.sunlit as ADMIN_TOTP_SECRET):")
        print("  setup key:", secret)
        print("  link:     ", otpauth_uri(secret, a.username))
    else:
        print(f"Admin authenticator set up for {a.username} from ADMIN_TOTP_SECRET (same app entry as before).")


if __name__ == "__main__":
    main()
