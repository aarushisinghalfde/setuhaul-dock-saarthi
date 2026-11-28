"""Thin database adapter: the same SQL (named `:param` placeholders) runs on SQLite (tests, offline) and
Postgres (local docker-compose, Neon). Timestamps are ISO-8601 text in IST (+05:30), as in the supplied
seed, so string comparison orders them correctly on both engines.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from common.settings import get_settings

_QUOTED = re.compile(r"('(?:[^']|'')*')")  # split keeps the literals at odd positions
_NAMED = re.compile(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)")


class IntegrityError(Exception):
    """Raised for unique/foreign-key violations on either engine (e.g. a slot already claimed)."""


class DB:
    def __init__(self, url: str | None = None):
        self.url = url or get_settings().database_url
        self.kind = "sqlite" if self.url.startswith("sqlite") else "postgres"

    # -- connections -------------------------------------------------------------------------------
    def connect(self):
        if self.kind == "sqlite":
            path = self.url.split("sqlite:///", 1)[1] if "sqlite:///" in self.url else ":memory:"
            conn = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 30000")
            return conn
        import psycopg  # installed with network access (requirements.txt)
        from psycopg.rows import dict_row

        return psycopg.connect(self.url, row_factory=dict_row, autocommit=True)

    @contextmanager
    def tx(self, conn=None) -> Iterator[Tx]:
        """One transaction. SQLite: BEGIN IMMEDIATE takes the write lock up front, so concurrent writers
        serialise (the unique slot-claim index still decides who wins). Postgres: READ COMMITTED +
        unique indexes + SELECT ... FOR UPDATE where the code locks rows."""
        own = conn is None
        conn = conn or self.connect()
        try:
            if self.kind == "sqlite":
                conn.execute("BEGIN IMMEDIATE")
            else:
                conn.execute("BEGIN")
            t = Tx(conn, self.kind)
            try:
                yield t
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        finally:
            if own:
                conn.close()

    def query(self, sql: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        conn = self.connect()
        try:
            return Tx(conn, self.kind).all(sql, params)
        finally:
            conn.close()

    def executescript(self, sql: str) -> None:
        conn = self.connect()
        try:
            if self.kind == "sqlite":
                conn.executescript(sql)
            else:
                conn.execute(sql)
        finally:
            conn.close()


class Tx:
    def __init__(self, conn, kind: str):
        self.conn, self.kind = conn, kind

    def _sql(self, sql: str) -> str:
        if self.kind == "postgres":
            sql = sql.replace("%", "%%")  # literal % (e.g. LIKE 'x%') must not look like a psycopg placeholder
            # named params -> psycopg style, but never inside a quoted literal ('DRV010:SHP1010', '11:00')
            sql = "".join(part if i % 2 else _NAMED.sub(r"%(\1)s", part)
                          for i, part in enumerate(_QUOTED.split(sql)))
            sql = sql.replace("INSERT OR IGNORE", "INSERT")  # callers add ON CONFLICT DO NOTHING
        return sql

    def run(self, sql: str, params: Mapping[str, Any] | None = None) -> int:
        # Postgres aborts the whole transaction on a failed statement, while SQLite only undoes that statement.
        # Callers catch IntegrityError and carry on (slot already taken -> SLOT_TAKEN / legacy conflict alert), so on
        # Postgres each write runs inside a savepoint: a caught error undoes just that statement, as on SQLite.
        # Savepoint control statements from callers (allocator trial passes) must not be wrapped: releasing our
        # own savepoint "w" would also release theirs, and their later ROLLBACK TO would fail on Postgres.
        pg = self.kind == "postgres" and not sql.lstrip().upper().startswith(("SAVEPOINT", "ROLLBACK", "RELEASE"))
        if pg:
            self.conn.execute("SAVEPOINT w")
        try:
            cur = self.conn.execute(self._sql(sql), dict(params or {}))
        except sqlite3.IntegrityError as e:  # normalise engine errors
            raise IntegrityError(str(e)) from e
        except Exception as e:  # psycopg.errors.UniqueViolation etc.
            if pg:
                self.conn.execute("ROLLBACK TO SAVEPOINT w")
            if type(e).__name__ in {"UniqueViolation", "ForeignKeyViolation", "IntegrityError", "CheckViolation"}:
                raise IntegrityError(str(e)) from e
            raise
        if pg:
            self.conn.execute("RELEASE SAVEPOINT w")
        return cur.rowcount

    def all(self, sql: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        cur = self.conn.execute(self._sql(sql), dict(params or {}))
        return [dict(r) for r in cur.fetchall()]

    def one(self, sql: str, params: Mapping[str, Any] | None = None) -> dict | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def lock(self, sql: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        """SELECT ... FOR UPDATE on Postgres; on SQLite the IMMEDIATE transaction already holds the lock."""
        return self.all(sql + (" FOR UPDATE" if self.kind == "postgres" else ""), params)
