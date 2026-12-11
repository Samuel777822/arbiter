"""Database access. SQLite on a laptop, PostgreSQL in production (DATABASE_URL), the same SQL for both ('?' placeholders).

Kept deliberately small: one connection per request (Flask `g`), plain SQL, rows returned as dicts."""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
import time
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


_POOLS: dict = {}
_POOL_LOCK = threading.Lock()
_POOL = None                         # kept for old callers: the web pool once made


def _env_num(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def pool(kind: str = "web"):
    """PostgreSQL connections, kept open and reused (27 Nov: opening a new one to Neon for every page took ~2 seconds).
    Idle ones close after 4 minutes, so the free database can still go to sleep after its 5 quiet minutes.
    11 Dec (audit BUG-008/028): two pools. "web" is for pages: a page waits at most ARBITER_DB_WAIT seconds (5) for a
    connection, then gets a "busy, try again" page instead of hanging 30 s. "engine" is for the worker's jobs, which hold a
    connection while they wait minutes for GitHub or a model: with their own pool they can never take the pages' connections
    (before, 20 worker threads held 20 of the 24 and every page queued behind them)."""
    global _POOL
    with _POOL_LOCK:
        if kind not in _POOLS:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            if kind == "engine":
                size, wait = int(_env_num("ARBITER_DB_POOL_ENGINE", _env_num("ARBITER_WORKERS", 20) + 4)), 60.0
            else:
                size, wait = int(_env_num("ARBITER_DB_POOL", 24)), _env_num("ARBITER_DB_WAIT", 5)
            _POOLS[kind] = ConnectionPool(database_url(), min_size=0, max_size=max(2, size), max_idle=240, timeout=wait,
                                          kwargs={"row_factory": dict_row, "connect_timeout": 5, "prepare_threshold": None},
                                          check=_check_if_idle, open=True, name=f"arbiter-{kind}")
            if kind == "web":
                _POOL = _POOLS[kind]
        return _POOLS[kind]


_LAST_USED: dict[int, float] = {}


def _check_if_idle(conn) -> None:
    """29 Nov: checking every connection before each page cost a round trip to the database on every click. A connection
    handed back in the last 30 seconds is alive, so only one that sat idle longer is checked."""
    if time.monotonic() - _LAST_USED.get(id(conn), 0.0) > 30:
        from psycopg_pool import ConnectionPool
        ConnectionPool.check_connection(conn)


def _timing():
    """Per-page database time and query count, for the Server-Timing header (only inside a request)."""
    try:
        from flask import g, has_request_context
        return g if has_request_context() else None
    except Exception:
        return None


def connect(kind: str = "web"):
    if is_postgres():
        return pool(kind).getconn()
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

    def __init__(self, conn=None, kind: str = "web"):
        self.kind = kind
        self.conn = conn or connect(kind)
        self._closed = False
        self._after: list = []               # 11 Dec: what to do once this transaction is committed (e.g. send its emails)
        self.memo: dict | None = None        # a page's handle sets {}: the same read runs once per page (29 Nov, speed)

    def _read(self, how: str, sql: str, params):
        """A read, remembered for the rest of the page when memo is on. Any write clears what was remembered."""
        if self.memo is None:
            rows = self.run(sql, params)
            return rows.fetchone() if how == "one" else rows.fetchall()
        key = (how, sql, tuple(params))
        if key not in self.memo:
            rows = self.run(sql, params)
            self.memo[key] = rows.fetchone() if how == "one" else rows.fetchall()
        return self.memo[key]

    def run(self, sql: str, params=()):
        if self.memo and not sql.lstrip()[:6].upper() == "SELECT":
            self.memo.clear()
        t = _timing()
        if t is None:
            return self.conn.execute(_sql(self.conn, sql), tuple(params))
        start = time.perf_counter()
        try:
            return self.conn.execute(_sql(self.conn, sql), tuple(params))
        finally:
            t.db_ms = getattr(t, "db_ms", 0.0) + (time.perf_counter() - start) * 1000
            t.db_n = getattr(t, "db_n", 0) + 1

    def one(self, sql: str, params=()) -> dict | None:
        row = self._read("one", sql, params)
        return dict(row) if row is not None else None

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self._read("all", sql, params)]

    def value(self, sql: str, params=(), default=None):
        row = self._read("one", sql, params)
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

    def insert_ignore(self, table: str, values: dict) -> bool:
        """INSERT ... ON CONFLICT DO NOTHING: True if the row went in, False if a unique rule already had one (another request
        won the race). Unlike catching the error, this never aborts a PostgreSQL transaction."""
        if not re.fullmatch(r"[a-z_]+", table) or any(not re.fullmatch(r"[a-z_]+", c) for c in values):
            raise ValueError("bad name")
        cols = list(values)
        cur = self.run(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) ON CONFLICT DO NOTHING",
                       [values[c] for c in cols])
        return cur.rowcount == 1

    def insert_many(self, table: str, rows: list[dict], conflict: str = "") -> None:
        """11 Dec (audit BUG-003): many rows of one table in one batch instead of one round trip per row (700 certificates were
        700 trips to the database; on psycopg executemany pipelines them). conflict: an "ON CONFLICT ..." clause to add."""
        if not rows:
            return
        if not re.fullmatch(r"[a-z_]+", table):
            raise ValueError("bad table name")
        cols = list(rows[0])
        if any(not re.fullmatch(r"[a-z_]+", c) for c in cols):
            raise ValueError("bad column name")
        if self.memo:
            self.memo.clear()
        sql = _sql(self.conn, f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) {conflict}".strip())
        params = [tuple(r[c] for c in cols) for r in rows]
        t, start = _timing(), time.perf_counter()
        if isinstance(self.conn, sqlite3.Connection):
            self.conn.executemany(sql, params)
        else:
            with self.conn.cursor() as cur:
                cur.executemany(sql, params)
        if t is not None:
            t.db_ms = getattr(t, "db_ms", 0.0) + (time.perf_counter() - start) * 1000
            t.db_n = getattr(t, "db_n", 0) + 1

    def on_commit(self, fn) -> None:
        """Run fn once this transaction is committed; dropped if it is rolled back (the transactional outbox: an email is
        sent only when what it announces is really saved)."""
        self._after.append(fn)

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
        if self.memo:
            self.memo.clear()
        self.conn.commit()
        after, self._after = self._after, []
        for fn in after:
            try:
                fn()
            except Exception:                    # the data is saved; a failed hook is retried by the worker's sweep
                import logging
                logging.getLogger("arbiter.db").exception("after-commit hook failed")

    def rollback(self):
        if self.memo:
            self.memo.clear()
        self._after = []
        self.conn.rollback()

    def __del__(self):
        """A handle dropped without close() still hands its connection back, so the pool can never run dry."""
        if not getattr(self, "_closed", True):
            self.close()

    def close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        self._after = []                         # never committed: nothing to announce
        try:
            if is_postgres() and _POOLS.get(self.kind) is not None and not isinstance(self.conn, sqlite3.Connection):
                _LAST_USED[id(self.conn)] = time.monotonic()
                _POOLS[self.kind].putconn(self.conn)    # back to its pool (rolled back there), ready for the next page
            else:
                self.conn.close()
        except Exception:
            pass


ADDED_COLUMNS = [
    ("team_members", "joined_via", "TEXT NOT NULL DEFAULT ''"),    # 28 Nov: created (the lead) | team_code | organizer
    ("certificates", "kind", "TEXT NOT NULL DEFAULT 'official'"),  # 28 Nov: official (the organizer's) | complimentary (Arbiter's)
    ("jobs", "started_at", "TEXT NOT NULL DEFAULT ''"),     # when a worker took the job: measured step times for the ETA
    ("org_judges", "title", "TEXT NOT NULL DEFAULT ''"),     # 27 Nov: a judge's qualification or title
    ("org_judges", "linkedin", "TEXT NOT NULL DEFAULT ''"),
    ("organizations", "contact_role", "TEXT NOT NULL DEFAULT ''"),
    ("payments", "order_id", "TEXT NOT NULL DEFAULT ''"),     # 27 Nov: Paytm
    ("payments", "paytm_status", "TEXT NOT NULL DEFAULT ''"),
    ("payments", "message", "TEXT NOT NULL DEFAULT ''"),
    ("payments", "created_by", "TEXT NOT NULL DEFAULT ''"),
    ("payments", "updated_at", "TEXT NOT NULL DEFAULT ''"),
    ("payments", "paid_at", "TEXT NOT NULL DEFAULT ''"),
    ("event_judges", "submitted_at", "TEXT NOT NULL DEFAULT ''"),  # 9 Dec (boss): the judge submitted their scores (locked)
    ("event_judges", "skipped_at", "TEXT NOT NULL DEFAULT ''"),    # the organizer continued without this judge's scores
    ("event_judges", "skipped_by", "TEXT NOT NULL DEFAULT ''"),
    ("outbox", "dedupe", "TEXT NOT NULL DEFAULT ''"),         # 11 Dec (audit): one email per key, ever (no double sends)
    ("outbox", "attempts", "INTEGER NOT NULL DEFAULT 0"),     # 11 Dec (audit BUG-029): tries so far
    ("outbox", "next_try_at", "TEXT NOT NULL DEFAULT ''"),    # when a failed email is tried again ('' = never)
    ("team_members", "event_id", "TEXT NOT NULL DEFAULT ''"),  # 11 Dec (audit BUG-006): so the database can say one team per person
    ("users", "session_version", "INTEGER NOT NULL DEFAULT 0"), # 11 Dec (audit BUG-015): signing out ends every copy of the cookie
]

# Indexes on columns added above: made after the columns exist (schema.sql runs first, on a database that may predate them)
ADDED_INDEXES = [
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_outbox_dedupe ON outbox(dedupe) WHERE dedupe != ''",
    # 11 Dec (audit BUG-010): each matches a WHERE on a page or job that runs for every team or person. Without one, the
    # database reads the whole table to find a few rows (a full scan, O(n)); a B-tree index finds them in O(log n).
    "CREATE INDEX IF NOT EXISTS idx_members_user ON team_members(user_id)",               # "which teams am I in?" on every page
    "CREATE INDEX IF NOT EXISTS idx_scores_judge ON judge_scores(event_id, judge_email)",  # a judge's own scores
    "CREATE INDEX IF NOT EXISTS idx_commits_time ON commits(team_id, committed_at)",       # a team's latest commit
    "CREATE INDEX IF NOT EXISTS idx_outbox_event ON outbox(event_id, kind)",               # an event's email progress
    "CREATE INDEX IF NOT EXISTS idx_judges_user ON event_judges(user_id)",                 # "which events do I judge?"
]

# 11 Dec (audit BUG-006 and races): rules the DATABASE keeps, so two requests at the same moment can't both break them (a
# check in Python sees the world before the other request commits). Made only if no row breaks the rule already; otherwise
# skipped and reported on the founders' health page, never "fixed" by changing anyone's data unasked.
UNIQUE_RULES = [
    ("idx_members_once", "team_members", "event_id, user_id", "event_id != ''", "one team per person per hackathon"),
    ("idx_certs_once", "certificates", "event_id, user_id, kind", "", "one certificate of each kind per person per hackathon"),
]
SKIPPED_RULES: list[str] = []


def lock_row(db: "DB", table: str, row_id: str) -> None:
    """Hold a row until this transaction ends (PostgreSQL's SELECT ... FOR UPDATE), so a check-then-write on it can't
    interleave with another request's (two people joining the last place in a team). SQLite runs one writer at a time."""
    if not re.fullmatch(r"[a-z_]+", table):
        raise ValueError("bad table name")
    if not isinstance(db.conn, sqlite3.Connection):
        db.run(f"SELECT id FROM {table} WHERE id = ? FOR UPDATE", (row_id,))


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
        db.run("UPDATE team_members SET event_id = (SELECT t.event_id FROM teams t WHERE t.id = team_members.team_id) "
               "WHERE event_id = ''")                          # memberships made before 11 Dec learn their hackathon
        for statement in ADDED_INDEXES:
            db.run(statement)
        SKIPPED_RULES.clear()
        for name, table, cols, where, rule in UNIQUE_RULES:
            broken = db.one(f"SELECT {cols}, COUNT(*) AS n FROM {table} {'WHERE ' + where if where else ''} "
                            f"GROUP BY {cols} HAVING COUNT(*) > 1 LIMIT 1")
            if broken:
                SKIPPED_RULES.append(f"{rule}: some rows already break it, so the database rule {name} was not made")
                import logging
                logging.getLogger("arbiter.db").warning("unique rule %s skipped: rows already break it (%s)", name, broken)
                continue
            db.run(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON {table}({cols}) {'WHERE ' + where if where else ''}".strip())
        db.commit()
    finally:
        db.close()
