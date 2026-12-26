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
        sql = self.schema_sql()
        statements = [s.strip() for s in _strip_comments(sql).split(";") if s.strip()]
        with self.connect() as conn:
            for statement in statements:
                if self.kind == "postgres":
                    conn.execute(statement)
                else:
                    conn.execute(statement)


def _strip_comments(sql: str) -> str:
    return "\n".join(line.split("--", 1)[0] for line in sql.splitlines())
