"""Rotate the demo passwords on a deployed database (only hashes are written; nothing is printed).

    $env:DATABASE_URL = <db url>; $env:NEW_STAFF_PASSWORD = <...>; $env:NEW_DRIVER_PASSWORD = <...>
    python -m scripts.set_passwords

Either variable may be left unset to keep that group's password. Booking-code sign-in for drivers is unaffected.
"""
from __future__ import annotations

import os
import sys

from common.db import DB
from scripts.load_seed import hash_password


def main() -> int:
    staff, driver = os.getenv("NEW_STAFF_PASSWORD"), os.getenv("NEW_DRIVER_PASSWORD")
    if not staff and not driver:
        print("Set NEW_STAFF_PASSWORD and/or NEW_DRIVER_PASSWORD first.", file=sys.stderr)
        return 2
    for name, pw in (("staff", staff), ("driver", driver)):
        if pw and len(pw) < 12:
            print(f"The new {name} password must be at least 12 characters.", file=sys.stderr)
            return 2
    db = DB()
    with db.tx() as t:
        if staff:
            n = t.run("UPDATE staff_accounts SET password_hash = :h", {"h": hash_password(staff)})
            print(f"staff accounts updated: {n}")
        if driver:
            n = t.run("UPDATE driver_accounts SET password_hash = :h", {"h": hash_password(driver)})
            print(f"driver accounts updated: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
