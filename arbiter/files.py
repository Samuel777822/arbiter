"""Files (teams' uploads and live-site screenshots), kept in the database.

Free hosts wipe their disk on every restart, so nothing that must last is written to disk. Files from before this change
(on disk under ARBITER_UPLOADS) are still read from there."""
from __future__ import annotations

from .db import DB, now


def image_mime(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def shrink_screenshot(png: bytes) -> tuple[bytes, str]:
    """A live-site screenshot as a JPEG (27 Nov: 200 teams' PNGs could fill the free database). Very tall pages are cut to
    the first 4,000 pixels. Falls back to the PNG if Pillow is missing or the image can't be read."""
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(png))
        im = im.convert("RGB")
        if im.height > 4000:
            im = im.crop((0, 0, im.width, 4000))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=78, optimize=True, progressive=True)
        data = out.getvalue()
        return (data, "image/jpeg") if len(data) < len(png) else (png, "image/png")
    except Exception:                                          # never lose a screenshot over a conversion problem
        return png, "image/png"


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
