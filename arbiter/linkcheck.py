"""Checking a team's links when they save them: does the GitHub repository exist (and is it public), and does the live site
open? Told to the team at once, in plain words, so broken or private links are fixed before the deadline.

The live-site check only ever visits public internet addresses: anything that resolves to a private, loopback or link-local
address (this server, its network, cloud metadata) is refused, at every redirect."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from . import github, teams as tm
from .db import now


def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, ValueError):
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


def check_live(url: str) -> dict:
    if not url:
        return {}
    current = url
    for _ in range(4):
        parts = urlsplit(current)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return {"ok": False, "text": "This doesn't look like a web address."}
        if not _public_host(parts.hostname):
            return {"ok": False, "text": "We couldn't reach this address from the internet."}
        try:
            resp = httpx.get(current, timeout=httpx.Timeout(8, connect=5), follow_redirects=False,
                             headers={"User-Agent": "Arbiter link check"})
        except httpx.HTTPError:
            return {"ok": False, "text": "It didn't open: the site took too long or refused the connection."}
        if resp.is_redirect and resp.headers.get("location"):
            current = urljoin(current, resp.headers["location"])
            continue
        if resp.status_code < 400:
            return {"ok": True, "text": "Your live site opens."}
        return {"ok": False, "text": f"The site answered with an error ({resp.status_code})."}
    return {"ok": False, "text": "The site keeps redirecting."}


def check_repo(url: str) -> dict:
    if not url:
        return {}
    parsed = tm.parse_repo(url)
    if not parsed:
        return {"ok": False, "text": "This isn't a GitHub repository link."}
    try:
        info = github.repo_info(*parsed)
    except github.GitHubError as exc:
        if getattr(exc, "status", 0) == 404:
            return {"ok": False, "text": "We couldn't find this repository. Check the spelling, or make it public."}
        return {"ok": None, "text": "We couldn't check it right now; we'll try again when you save."}
    if info.get("private"):
        return {"ok": False, "text": "The repository is private. Make it public so Arbiter and the judges can read it."}
    return {"ok": True, "text": "Found on GitHub, and public."}


def check_team(db, team: dict) -> dict:
    """Check both links and remember the result for the team's pages."""
    from . import engine
    result = {"repo": check_repo(team.get("repo_url", "")), "live": check_live(team.get("live_url", "")),
              "repo_url": team.get("repo_url", ""), "live_url": team.get("live_url", ""), "at": now()}
    engine.put_facts(db, team["id"], "linkcheck", result)
    return result


def last(db, team: dict) -> dict:
    """The last check, if it is still about the links the team has now."""
    from . import engine
    r = engine.get_facts(db, team["id"], "linkcheck")
    if r and r.get("repo_url") == team.get("repo_url", "") and r.get("live_url") == team.get("live_url", ""):
        return r
    return {}
