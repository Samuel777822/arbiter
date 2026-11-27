"""Database access. SQLite on a laptop, PostgreSQL in production (DATABASE_URL), the same SQL for both ('?' placeholders).

Kept deliberately small: one connection per request (Flask `g`), plain SQL, rows returned as dicts."""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return str(uuid.uuid4())


def short_code(n: int = 8) -> str:
    """A code people can type: no 0/O or 1/l/I confusion."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def slugify(text: str, fallback: str = "item") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:60] or fallback


def database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def is_postgres() -> bool:
    return database_url().startswith(("postgres://", "postgresql://"))


def connect():
    if is_postgres():
        import psycopg                                  # only needed on the server
        from psycopg.rows import dict_row
        return psycopg.connect(database_url(), row_factory=dict_row, connect_timeout=10,
                               prepare_threshold=None)   # safe behind Neon's connection pooler too
    if os.getenv("APP_ENV", "development").lower() == "production":
        raise RuntimeError("DATABASE_URL must point to PostgreSQL in production")
    conn = sqlite3.connect(os.getenv("ARBITER_DB_PATH", "arbiter.db"), timeout=60, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 60000")         # many workers write at once: wait for each other, never fail
    conn.execute("PRAGMA journal_mode = WAL")           # pages keep reading while workers write
    return conn


def _sql(conn, sql: str) -> str:
    if isinstance(conn, sqlite3.Connection):
        return sql
    return sql.replace("%", "%%").replace("?", "%s")


class DB:
    """A thin wrapper: db.one / db.all / db.run / db.insert, committed by the caller (db.commit) or the request teardown."""

    def __init__(self, conn=None):
        self.conn = conn or connect()

    def run(self, sql: str, params=()):
        return self.conn.execute(_sql(self.conn, sql), tuple(params))

    def one(self, sql: str, params=()) -> dict | None:
        row = self.run(sql, params).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self.run(sql, params).fetchall()]

    def value(self, sql: str, params=(), default=None):
        row = self.run(sql, params).fetchone()
        if row is None:
            return default
        return list(dict(row).values())[0]

    def insert(self, table: str, values: dict) -> dict:
        if not re.fullmatch(r"[a-z_]+", table):
            raise ValueError("bad table name")
        cols = list(values)
        if any(not re.fullmatch(r"[a-z_]+", c) for c in cols):
            raise ValueError("bad column name")
        self.run(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", [values[c] for c in cols])
        return values

    def update(self, table: str, key: dict, values: dict) -> None:
        if not re.fullmatch(r"[a-z_]+", table) or any(not re.fullmatch(r"[a-z_]+", c) for c in [*key, *values]):
            raise ValueError("bad name")
        sets = ", ".join(f"{c} = ?" for c in values)
        where = " AND ".join(f"{c} = ?" for c in key)
        self.run(f"UPDATE {table} SET {sets} WHERE {where}", [*values.values(), *key.values()])

    def audit(self, action: str, actor_email: str = "", org_id: str = "", event_id: str = "", **detail) -> None:
        self.insert("audit_log", {"id": new_id(), "actor_email": actor_email, "org_id": org_id, "event_id": event_id,
                                  "action": action, "detail": json.dumps(detail)[:4000], "created_at": now()})

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass


ADDED_COLUMNS = [
    ("jobs", "started_at", "TEXT NOT NULL DEFAULT ''"),     # when a worker took the job: measured step times for the ETA
]


def _columns(db: DB, table: str) -> set[str]:
    if is_postgres():
        return {r["column_name"] for r in db.all("SELECT column_name FROM information_schema.columns WHERE table_name = ?", (table,))}
    return {r["name"] for r in db.all(f"PRAGMA table_info({table})")}


def init_db() -> None:
    db = DB()
    try:
        text = "\n".join(line.split("--", 1)[0] for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines())
        if is_postgres():
            text = text.replace(" BLOB ", " BYTEA ")          # the one type the two databases name differently
        for statement in text.split(";"):                   # comments are gone first, so a ';' in a comment can't split
            if statement.strip():
                db.run(statement.strip())
        for table, column, ddl in ADDED_COLUMNS:            # columns added after a database was first made
            if column not in _columns(db, table):
                db.run(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        db.commit()
    finally:
        db.close()
