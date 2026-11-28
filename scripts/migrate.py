"""Apply db/migrations/*.sql to the current DATABASE_URL without resetting data (every statement is IF NOT EXISTS).

    $env:DATABASE_URL = <Supabase URL>; python -m scripts.migrate
"""
from __future__ import annotations

from common.db import DB
from common.settings import ROOT


def main() -> None:
    db = DB()
    for mig in sorted((ROOT / "db" / "migrations").glob("*.sql")):
        db.executescript(mig.read_text(encoding="utf-8"))
        print("applied", mig.name)


if __name__ == "__main__":
    main()
