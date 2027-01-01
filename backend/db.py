"""Small database layer.

PostgreSQL in production, SQLite for local work and tests. Every query is
written with :name placeholders and values are always passed separately, so
user input never becomes part of the SQL text.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"
_NAMED = re.compile(r"(?<![:\w]):([a-z_][a-z0-9_]*)")


def _to_pyformat(sql: str) -> str:
    """Turn :name placeholders into %(name)s for psycopg."""
    return _NAMED.sub(r"%(\1)s", sql.replace("%", "%%"))


class Database:
    def __init__(self, url: str):
        self.url = url
        if url.startswith("sqlite:///"):
            self.kind = "sqlite"
            self._path = url[len("sqlite:///"):] or ":memory:"
            self._memory_conn: sqlite3.Connection | None = None
        elif url.startswith(("postgres://", "postgresql://")):
            self.kind = "postgres"
        else:
            raise ValueError("DATABASE_URL must start with postgresql:// or sqlite:///")

    # -- connections -----------------------------------------------------
    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.kind == "sqlite":
            conn = self._sqlite_conn()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                if self._path != ":memory:":
                    conn.close()
        else:
            import psycopg  # imported here so tests without Postgres don't need it
            from psycopg.rows import dict_row

            with psycopg.connect(self.url, row_factory=dict_row, connect_timeout=10) as conn:
                yield conn

    def _sqlite_conn(self) -> sqlite3.Connection:
        if self._path == ":memory:":
            if self._memory_conn is None:
                self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._memory_conn.row_factory = sqlite3.Row
            return self._memory_conn
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    # -- queries ---------------------------------------------------------
    def _run(self, conn: Any, sql: str, params: dict[str, Any] | None):
        params = params or {}
        if self.kind == "postgres":
            return conn.execute(_to_pyformat(sql), params)
        return conn.execute(sql, params)

    def fetch_all(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in self._run(conn, sql, params).fetchall()]

    def fetch_one(self, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = self._run(conn, sql, params).fetchone()
            return dict(row) if row is not None else None

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> int:
        with self.connect() as conn:
            return self._run(conn, sql, params).rowcount

    def transaction(self):
        """Use for several statements that must succeed or fail together."""
        return self.connect()

    def run(self, conn: Any, sql: str, params: dict[str, Any] | None = None):
        return self._run(conn, sql, params)

    # -- schema ----------------------------------------------------------
    def schema_sql(self) -> str:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        if self.kind == "sqlite":
            sql = sql.replace("BIGSERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
        return sql

    def init_schema(self) -> None:
        """Create tables if missing, then bring an older table up to date. Safe to run again."""
        sql = self.schema_sql()
        statements = [s.strip() for s in _strip_comments(sql).split(";") if s.strip()]
        with self.connect() as conn:
            for statement in statements:
                conn.execute(statement)
            self._migrate(conn)

    # Columns added after the first release. Fixed text only, never user input.
    _ADDED_COLUMNS = (
        ("metric_ref", "TEXT"),
        ("claim_bound", "TEXT NOT NULL DEFAULT 'about'"),
        ("preapproved", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("rejected", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("origin", "TEXT NOT NULL DEFAULT 'manual'"),
        ("hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("auto_published", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("hold_reason", "TEXT NOT NULL DEFAULT ''"),
        ("confirm_value", "DOUBLE PRECISION"),
        ("confirm_at", "TEXT"),
    )
    _WATCH_COLUMNS = (
        ("top_holders", "TEXT NOT NULL DEFAULT '[]'"),
        ("holders_as_of", "TEXT NOT NULL DEFAULT ''"),
        ("holders_block", "BIGINT"),
        ("holders_note", "TEXT NOT NULL DEFAULT ''"),
    )
    _METRIC_CHECK = (
        "CHECK (metric IN ('manual', 'erc20_total_supply', 'erc20_balance', 'erc20_cap', "
        "'native_balance', 'spl_total_supply', 'spl_balance', 'tvl_usd', "
        "'fees_usd', 'revenue_usd', 'dex_volume_usd', 'listed_circulating'))"
    )

    def _migrate(self, conn: Any) -> None:
        if self.kind == "postgres":
            conn.execute("ALTER TABLE supply_checks ADD COLUMN IF NOT EXISTS contracts TEXT NOT NULL DEFAULT '[]'")
            conn.execute("ALTER TABLE supply_checks ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT '{}'")
            conn.execute("ALTER TABLE token_watch ADD COLUMN IF NOT EXISTS market TEXT NOT NULL DEFAULT '{}'")
            for name, ddl in self._WATCH_COLUMNS:
                conn.execute(f"ALTER TABLE token_watch ADD COLUMN IF NOT EXISTS {name} {ddl}")
            conn.execute("ALTER TABLE correction_requests ADD COLUMN IF NOT EXISTS page TEXT NOT NULL DEFAULT ''")
            conn.execute("ALTER TABLE correction_requests ALTER COLUMN claim_id DROP NOT NULL")
            for name, ddl in self._ADDED_COLUMNS:
                conn.execute(f"ALTER TABLE claims ADD COLUMN IF NOT EXISTS {name} {ddl}")
            row = conn.execute(
                "SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint WHERE conname = 'claims_metric_check'"
            ).fetchone()
            if row is None or "listed_circulating" not in row["def"]:
                conn.execute("ALTER TABLE claims DROP CONSTRAINT IF EXISTS claims_metric_check")
                conn.execute(f"ALTER TABLE claims ADD CONSTRAINT claims_metric_check {self._METRIC_CHECK}")
        else:
            supply_cols = {r[1] for r in conn.execute("PRAGMA table_info(supply_checks)").fetchall()}
            if "contracts" not in supply_cols:
                conn.execute("ALTER TABLE supply_checks ADD COLUMN contracts TEXT NOT NULL DEFAULT '[]'")
            if "market" not in supply_cols:
                conn.execute("ALTER TABLE supply_checks ADD COLUMN market TEXT NOT NULL DEFAULT '{}'")
            request_cols = {r[1] for r in conn.execute("PRAGMA table_info(correction_requests)").fetchall()}
            if "page" not in request_cols:
                conn.execute("ALTER TABLE correction_requests ADD COLUMN page TEXT NOT NULL DEFAULT ''")
            watch_cols = {r[1] for r in conn.execute("PRAGMA table_info(token_watch)").fetchall()}
            if "market" not in watch_cols:
                conn.execute("ALTER TABLE token_watch ADD COLUMN market TEXT NOT NULL DEFAULT '{}'")
            for name, ddl in self._WATCH_COLUMNS:
                if name not in watch_cols:
                    conn.execute(f"ALTER TABLE token_watch ADD COLUMN {name} {ddl}")
            have = {r[1] for r in conn.execute("PRAGMA table_info(claims)").fetchall()}
            for name, ddl in self._ADDED_COLUMNS:
                if name not in have:
                    conn.execute(f"ALTER TABLE claims ADD COLUMN {name} {ddl}")
            # SQLite can't change a CHECK in place. An old local database keeps the old
            # metric list; delete local.db and run init_db.py again to get the new one.


def _strip_comments(sql: str) -> str:
    return "\n".join(line.split("--", 1)[0] for line in sql.splitlines())
