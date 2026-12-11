"""Rate limits for the forms a stranger could hammer: sign-up, contact, hackathon codes and team codes.

11 Dec (audit BUG-020): counted in the database (rate_hits), so every web process shares one count and a deploy doesn't reset
it; in memory only when there is no database at hand. Each person is counted by their account when signed in, else by their
address (client_ip: never a header a visitor could forge). Too many tries in the window get a calm "please wait"."""
from __future__ import annotations

import ipaddress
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


# 2 Dec (security review): Cloudflare's published ranges (cloudflare.com/ips). CF-Connecting-IP is believed only when the
# request really reached us from one of them; anyone else could write that header themselves.
CLOUDFLARE = [ipaddress.ip_network(n) for n in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22", "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32",
    "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32")]


INTERNAL = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "100.64.0.0/10",
                                             "::1/128", "fc00::/7", "fe80::/10")]


def _internal(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return True
    return any(ip in net for net in INTERNAL)


def _from_cloudflare(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(ip in net for net in CLOUDFLARE)


def client_ip() -> str:
    """The visitor's address, from what can't be forged: the LAST X-Forwarded-For entry is the address that connected to our
    host (Render's proxy adds it; a client can only add entries before it), else the socket's own address. Only when that
    connection came from Cloudflare is Cloudflare's CF-Connecting-IP believed."""
    chain = [x.strip() for x in (request.headers.get("X-Forwarded-For") or "").split(",") if x.strip()]
    hops = [x for x in reversed(chain) if not _internal(x)]       # our own host's internal proxies don't count as visitors
    peer = hops[0] if hops else (chain[-1] if chain else (request.remote_addr or ""))
    real = (request.headers.get("CF-Connecting-IP") or "").strip()
    return real if real and _from_cloudflare(peer) else peer


def who() -> str:
    user = getattr(g, "user", None)
    if user:
        return "u:" + user["id"]
    return "ip:" + (client_ip() or "?")


def too_many(endpoint: str) -> bool:
    """Count this try; True when this person has used up their tries for this form.
    A fixed-window counter: tries are counted per window of `window` seconds with one atomic upsert (INSERT ... ON CONFLICT
    DO UPDATE ... RETURNING), so two processes counting at once can't both miss each other's try."""
    if endpoint not in LIMITS:
        return False
    limit, window = LIMITS[endpoint]
    now = time.time()
    db = getattr(g, "db", None)
    if db is None:
        return _too_many_here(endpoint, limit, window, now)
    slot = int(now // window)
    key = f"{endpoint}|{who()}"[:200]
    row = db.run("INSERT INTO rate_hits (key, slot, n, expires_at) VALUES (?, ?, 1, ?) "
                 "ON CONFLICT (key, slot) DO UPDATE SET n = rate_hits.n + 1 RETURNING n",
                 (key, slot, (slot + 1) * window)).fetchone()
    if int(now) % 97 == 0:                              # now and then, forget windows that are over
        db.run("DELETE FROM rate_hits WHERE expires_at < ?", (int(now),))
    return int(dict(row)["n"]) > limit


def _too_many_here(endpoint: str, limit: int, window: int, now: float) -> bool:
    key = (endpoint, who())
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
    """Tests: forget every count (in memory; each test has its own database)."""
    with _lock:
        _hits.clear()
