"""Rotate the demo passwords on a deployed database (only hashes are written; nothing is printed).

    $env:DATABASE_URL = <db url>; $env:NEW_STAFF_PASSWORD = <...>; $env:NEW_DRIVER_PASSWORD = <...>; $env:NEW_ADMIN_PASSWORD = <...>
    python -m scripts.set_passwords

Either variable may be left unset to keep that group's password. Booking-code sign-in for drivers is unaffected.
"""
from __future__ import annotations

import os
import sys

from common.db import DB
from scripts.load_seed import hash_password


def main() -> int:
    staff, driver, admin = (os.getenv("NEW_STAFF_PASSWORD"), os.getenv("NEW_DRIVER_PASSWORD"),
                            os.getenv("NEW_ADMIN_PASSWORD"))
    if not staff and not driver and not admin:
        print("Set NEW_STAFF_PASSWORD, NEW_DRIVER_PASSWORD and/or NEW_ADMIN_PASSWORD first.", file=sys.stderr)
        return 2
    for name, pw in (("staff", staff), ("driver", driver), ("admin", admin)):
        if pw and len(pw) < 12:
            print(f"The new {name} password must be at least 12 characters.", file=sys.stderr)
            return 2
    db = DB()
    with db.tx() as t:
        if staff:  # coordinators and shift managers (the admin has its own password)
            n = t.run("UPDATE staff_accounts SET password_hash = :h WHERE role <> 'admin'", {"h": hash_password(staff)})
            print(f"staff accounts updated: {n}")
        if admin:
            n = t.run("UPDATE staff_accounts SET password_hash = :h WHERE role = 'admin'", {"h": hash_password(admin)})
            print(f"admin accounts updated: {n}")
        if driver:
            n = t.run("UPDATE driver_accounts SET password_hash = :h", {"h": hash_password(driver)})
            print(f"driver accounts updated: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
