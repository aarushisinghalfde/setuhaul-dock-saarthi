"""One clock for every process (R5 fix). The snapshot is from 4 Aug 2026, so scenario mode pins "now".
The pinned time lives in the `scenario_clock` table so the gateway, scheduler and scenario runner agree;
the environment variable seeds it. All times are IST (+05:30) ISO-8601 strings, like the seed data.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def fmt(dt: datetime) -> str:
    return dt.astimezone(IST).replace(microsecond=0).isoformat()


def add_minutes(ts: str, minutes: float) -> str:
    return fmt(parse(ts) + timedelta(minutes=minutes))


def minutes_between(a: str, b: str) -> float:
    return (parse(b) - parse(a)).total_seconds() / 60.0


class Clock:
    """`now()` returns an IST ISO string. Mode `pinned` reads the DB row (offset advances with `advance`)."""

    def __init__(self, db=None, pinned: str | None = None, mode: str = "pinned"):
        self.db, self.mode, self._pinned = db, mode, pinned

    def now(self) -> str:
        if self.mode == "real":
            return fmt(datetime.now(IST))
        if self.db is not None:
            row = self.db.query("SELECT pinned_at, offset_s FROM scenario_clock WHERE id = 1")
            if row:
                return fmt(parse(row[0]["pinned_at"]) + timedelta(seconds=row[0]["offset_s"] or 0))
        return self._pinned or "2026-08-04T10:15:00+05:30"

    def advance(self, seconds: int) -> None:
        if self.db is not None:
            conn = self.db.connect()
            try:
                conn.execute("UPDATE scenario_clock SET offset_s = offset_s + ? WHERE id = 1"
                             if self.db.kind == "sqlite" else
                             "UPDATE scenario_clock SET offset_s = offset_s + %s WHERE id = 1", (seconds,))
            finally:
                conn.close()

    def set(self, ts: str) -> None:
        if self.db is not None:
            conn = self.db.connect()
            try:
                q = ("UPDATE scenario_clock SET pinned_at = ?, offset_s = 0 WHERE id = 1" if self.db.kind == "sqlite"
                     else "UPDATE scenario_clock SET pinned_at = %s, offset_s = 0 WHERE id = 1")
                conn.execute(q, (ts,))
            finally:
                conn.close()
