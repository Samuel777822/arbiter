"""Rate limits for the forms a stranger could hammer: sign-up, contact, hackathon codes and team codes.

Kept in memory, which is right for one web process (Render runs one). Each person is counted by their account when signed in,
else by their address as Cloudflare or Render passes it on. Too many tries in the window get a calm "please wait"."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from flask import g, request

# endpoint: (tries allowed, window in seconds)
LIMITS = {
    "contact_send": (10, 3600),          # messages to the founders, per address (the form also allows 5 per browser)
    "request_org": (5, 3600),            # new organizations (each one emails the founders)
    "join_event": (20, 600),             # hackathon codes typed in: stops guessing
    "team_join": (20, 600),              # team codes typed in: stops guessing
    "dev_login": (30, 600),
    "certificate_check": (60, 600),      # 1 Dec: certificate codes looked up: a person checks a few, a guesser thousands
}
_hits: dict[tuple[str, str], deque] = defaultdict(deque)
_lock = threading.Lock()


def who() -> str:
    user = getattr(g, "user", None)
    if user:
        return "u:" + user["id"]
    ip = request.headers.get("CF-Connecting-IP") or (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return "ip:" + (ip or request.remote_addr or "?")


def too_many_overall(endpoint: str, limit: int, window: int, count: bool = True) -> bool:
    """1 Dec (security review): a cap for EVERYONE together, so it holds even if a guesser fakes the IP headers that who()
    reads. count=False only asks whether the cap is reached."""
    key, now = (endpoint, "*"), time.time()
    with _lock:
        q = _hits[key]
        while q and q[0] < now - window:
            q.popleft()
        if len(q) >= limit:
            return True
        if count:
            q.append(now)
    return False


def too_many(endpoint: str) -> bool:
    """Count this try; True when this person has used up their tries for this form."""
    if endpoint not in LIMITS:
        return False
    limit, window = LIMITS[endpoint]
    key, now = (endpoint, who()), time.time()
    with _lock:
        q = _hits[key]
        while q and q[0] < now - window:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
        if len(_hits) > 50_000:                       # never grow without end
            for k in [k for k, v in _hits.items() if not v or v[-1] < now - 3600][:25_000]:
                _hits.pop(k, None)
    return False


def reset() -> None:
    with _lock:
        _hits.clear()
