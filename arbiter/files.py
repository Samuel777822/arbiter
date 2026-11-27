"""Files (teams' uploads and live-site screenshots), kept in the database.

Free hosts wipe their disk on every restart, so nothing that must last is written to disk. Files from before this change
(on disk under ARBITER_UPLOADS) are still read from there."""
from __future__ import annotations

from .db import DB, now


def put(db: DB, key: str, data: bytes, mime: str = "") -> None:
    db.run("DELETE FROM stored_files WHERE key = ?", (key,))
    db.insert("stored_files", {"key": key, "mime": mime, "size_bytes": len(data), "data": data, "created_at": now()})


def get(db: DB, key: str | None) -> bytes | None:
    if not key or ".." in key:
        return None
    row = db.one("SELECT data FROM stored_files WHERE key = ?", (key,))
    if row:
        return bytes(row["data"])
    from . import teams as tm
    path = tm.upload_root() / key                           # an older file, saved on disk before files moved here
    return path.read_bytes() if path.is_file() else None


def delete_event(db: DB, event_id: str) -> None:
    db.run("DELETE FROM stored_files WHERE key LIKE ?", (event_id + "/%",))
