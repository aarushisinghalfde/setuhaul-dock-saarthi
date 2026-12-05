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


def real_now() -> str:
    return fmt(datetime.now(IST))


def is_real(row_mode: str | None = None) -> bool:
    """Real wall-clock time when SCENARIO_CLOCK=real, or when the database's clock row says mode 'real' (set by
    `load_seed --date ... --clock real` for a live deployment). Tests and replays keep the pinned snapshot time."""
    from common.settings import get_settings

    return get_settings().scenario_clock == "real" or row_mode == "real"


class Clock:
    """`now()` returns an IST ISO string: real time in production, or the pinned snapshot time (offset advances with
    `advance`) for tests and replays."""

    def __init__(self, db=None, pinned: str | None = None, mode: str = "pinned"):
        self.db, self.mode, self._pinned = db, mode, pinned

    def now(self) -> str:
        if self.mode == "real" or is_real():
            return real_now()
        if self.db is not None:
            row = self.db.query("SELECT mode, pinned_at, offset_s FROM scenario_clock WHERE id = 1")
            if row:
                if is_real(row[0]["mode"]):
                    return real_now()
                return fmt(parse(row[0]["pinned_at"]) + timedelta(seconds=row[0]["offset_s"] or 0))
        return self._pinned or "2026-08-04T10:15:00+05:30"

    def is_real(self) -> bool:
        if self.mode == "real" or is_real():
            return True
        if self.db is not None:
            row = self.db.query("SELECT mode FROM scenario_clock WHERE id = 1")
            return bool(row) and is_real(row[0]["mode"])
        return False

    def advance(self, seconds: int) -> None:
        if self.is_real():
            raise ValueError("the clock follows real time; it cannot be advanced")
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
