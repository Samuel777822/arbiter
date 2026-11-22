"""Event time. Organizers enter times as they read them on a wall clock in the event's time zone ('2026-12-05T09:00'); every
comparison happens in that zone. Tests move time with set_now()."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

_FIXED: datetime | None = None


def set_now(value: datetime | None) -> None:
    """Freeze 'now' (UTC) for tests. None = the real clock."""
    global _FIXED
    _FIXED = value


def utcnow() -> datetime:
    return _FIXED or datetime.now(timezone.utc)


def tz(name: str):
    try:
        return ZoneInfo(name or "Asia/Kolkata")
    except Exception:
        return timezone(timedelta(hours=5, minutes=30))


def local_now(tz_name: str = "Asia/Kolkata") -> str:
    """'YYYY-MM-DDTHH:MM' in the event's zone, comparable with what organizers typed."""
    return utcnow().astimezone(tz(tz_name)).strftime("%Y-%m-%dT%H:%M")


def to_utc(local: str, tz_name: str = "Asia/Kolkata") -> datetime | None:
    try:
        return datetime.strptime(local[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=tz(tz_name)).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def utc_iso(local: str, tz_name: str = "Asia/Kolkata") -> str:
    """GitHub wants ISO-8601 UTC ('2026-12-05T03:30:00Z')."""
    d = to_utc(local, tz_name)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else ""


def passed(local: str, tz_name: str = "Asia/Kolkata") -> bool:
    return bool(local) and local_now(tz_name) >= local[:16]


def pretty(local: str) -> str:
    """'Sat 5 Dec, 9:00 am'."""
    try:
        d = datetime.strptime((local or "")[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        return local or "—"
    hour = d.hour % 12 or 12                        # portable: no %-d / %-I (they fail on Windows)
    return f"{d:%a} {d.day} {d:%b}, {hour}:{d:%M} {'am' if d.hour < 12 else 'pm'}"
