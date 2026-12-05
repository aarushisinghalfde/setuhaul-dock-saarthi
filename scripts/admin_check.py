"""Why can't the admin sign in at /admin? Checks the live database and (with --fix) repairs it. Prints no secrets.

    python -m scripts.admin_check            # diagnose only
    python -m scripts.admin_check --fix      # unlock, set a new admin password (hidden prompt), clear a half-done setup
    python -m scripts.admin_check --fix --new-authenticator   # also forget the authenticator: next sign-in shows a new key

Reads DATABASE_URL from the environment, else from .env.sunlit in the current folder.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
from pathlib import Path


def _load_env() -> None:
    if os.getenv("DATABASE_URL"):
        return
    p = Path(".env.sunlit")
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
            if m and m.group(1) == "DATABASE_URL":
                os.environ["DATABASE_URL"] = m.group(2).strip().strip('"').strip("'")


def diagnose(db, username: str, now: str) -> list[str]:
    problems: list[str] = []
    acct = db.query("SELECT username, role, active, password_hash, cognito_sub FROM staff_accounts WHERE username = :u",
                    {"u": username})
    if not acct:
        return [f"No account called '{username}'. Re-run the reset (load_seed) or check the username."]
    a = acct[0]
    print(f"account       : {a['username']}  role={a['role']}  active={a['active']}")
    if a["role"] != "admin":
        problems.append("The account's role is not admin, so /admin refuses it.")
    if not a["active"]:
        problems.append("The account is deactivated.")
    print(f"password set  : {'yes' if a['password_hash'] else 'NO'}")
    if not a["password_hash"]:
        problems.append("No password is set for the admin.")
    print(f"cognito user  : {'linked' if a['cognito_sub'] else 'NOT LINKED'}")
    if not a["cognito_sub"]:
        problems.append("Not linked to Cognito: run `python -m scripts.provision_cognito` (the code step fails with "
                        "'Sign-in is not set up for this account yet').")
    lock = db.query("SELECT failed_attempts, locked_until FROM staff_lockouts WHERE username = :u", {"u": username})
    if lock:
        lk = lock[0]
        locked = bool(lk["locked_until"]) and lk["locked_until"] > now
        print(f"failed tries  : {lk['failed_attempts']}  locked={'until ' + lk['locked_until'] if locked else 'no'}")
        if locked:
            problems.append("Locked after too many wrong passwords (15 min). --fix unlocks it.")
    mfa = db.query("SELECT created_at FROM admin_mfa WHERE username = :u", {"u": username})
    pend = db.query("SELECT created_at FROM admin_mfa_pending WHERE username = :u", {"u": username})
    print(f"authenticator : {'set up on ' + str(mfa[0]['created_at']) if mfa else 'not set up'}"
          f"{' (a setup key was shown and not confirmed yet)' if pend and not mfa else ''}")
    if mfa:
        print("                -> sign-in asks for the 6-digit code from the app entry made at that time. If that "
              "entry is gone, use --fix --new-authenticator.")
    rows = db.query("""SELECT at, action, reason FROM audit_log WHERE actor = :u OR entity = :u
                       ORDER BY at DESC LIMIT 8""", {"u": username})
    print("recent events :")
    for r in rows:
        print(f"   {r['at']}  {r['action']}  {r['reason'] or ''}")
    last = rows[0]["action"] if rows else None
    if last in ("login_refused", "admin_login_refused"):
        problems.append("The last attempt was refused at the password step: the password typed is not the admin "
                        "password stored in the database. --fix sets a new one.")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", default="admin")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--new-authenticator", action="store_true")
    args = ap.parse_args()
    _load_env()
    if not os.getenv("DATABASE_URL"):
        print("DATABASE_URL not set and .env.sunlit not found here. Run from the repo root.")
        return 2
    from common.clock import real_now
    from common.db import DB

    db, now, u = DB(), real_now(), args.username.strip().lower()
    problems = diagnose(db, u, now)
    print()
    print("\n".join(f"PROBLEM: {p}" for p in problems) if problems else "No problem found in the database.")
    if not args.fix:
        if problems:
            print("\nRun again with --fix to repair.")
        return 1 if problems else 0
    from scripts.load_seed import hash_password

    pw = getpass.getpass("New admin password (min 12 chars, hidden): ")
    if len(pw) < 12 or pw != getpass.getpass("Repeat it: "):
        print("Too short or the two entries differ. Nothing changed.")
        return 2
    with db.tx() as t:
        t.run("UPDATE staff_accounts SET password_hash = :h, active = 1 WHERE username = :u AND role = 'admin'",
              {"h": hash_password(pw), "u": u})
        t.run("UPDATE staff_lockouts SET failed_attempts = 0, locked_until = NULL WHERE username = :u", {"u": u})
        t.run("DELETE FROM admin_mfa_pending WHERE username = :u", {"u": u})
        if args.new_authenticator:
            t.run("DELETE FROM admin_mfa WHERE username = :u", {"u": u})
    print("Fixed: password set, lockout cleared"
          + (", authenticator reset (the next sign-in shows a setup key to scan)." if args.new_authenticator else "."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
