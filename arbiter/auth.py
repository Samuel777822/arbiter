"""Signing in with Google (the only way in). On a laptop, a test sign-in lets us try every role without Google keys; it is
refused in production and from anything but localhost."""
from __future__ import annotations

import os
import re
import secrets
from functools import wraps
from urllib.parse import urlencode, urlsplit

import httpx
from flask import abort, current_app, g, redirect, request, session

from . import people

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"


def google_settings() -> tuple[str, str, str]:
    cid, secret, redirect_uri = (os.getenv(k, "").strip() for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI"))
    if not (cid and secret and redirect_uri):
        raise RuntimeError("Google sign-in is not set up yet.")
    if urlsplit(redirect_uri).path != "/auth/google/callback":
        raise RuntimeError("GOOGLE_REDIRECT_URI must end with /auth/google/callback")
    return cid, secret, redirect_uri


def google_login_url() -> str:
    cid, _secret, redirect_uri = google_settings()
    state = secrets.token_urlsafe(32)
    session["oauth_state"] = state
    return GOOGLE_AUTH + "?" + urlencode({"client_id": cid, "redirect_uri": redirect_uri, "response_type": "code",
                                          "scope": "openid email profile", "state": state, "prompt": "select_account"})


def google_identity(code: str, state: str) -> dict:
    """Exchange Google's code for a verified identity: a verified email, Google's account id, and name/photo."""
    expected = session.pop("oauth_state", "")
    if not state or not expected or not secrets.compare_digest(state, expected):
        raise ValueError("Sign-in expired. Please try again.")
    cid, secret, redirect_uri = google_settings()
    try:
        tok = httpx.post(GOOGLE_TOKEN, data={"code": code, "client_id": cid, "client_secret": secret,
                                             "redirect_uri": redirect_uri, "grant_type": "authorization_code"}, timeout=10)
        if tok.status_code != 200 or not tok.json().get("id_token"):
            raise ValueError("Google could not complete sign-in. Please try again.")
        info = httpx.get(GOOGLE_TOKENINFO, params={"id_token": tok.json()["id_token"]}, timeout=10)
        if info.status_code != 200:
            raise ValueError("Google could not verify the account. Please try again.")
        claims = info.json()
    except httpx.HTTPError:
        raise ValueError("Google could not be reached. Please try again.") from None
    if (claims.get("aud") != cid or claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
            or not claims.get("sub") or claims.get("email_verified") not in (True, "true")
            or not EMAIL_RE.fullmatch(str(claims.get("email", "")))):
        raise ValueError("Please use a Google account with a verified email address.")
    return {"email": claims["email"].lower(), "sub": str(claims["sub"]), "name": claims.get("name", ""),
            "picture": claims.get("picture", "")}


def dev_login_allowed() -> bool:
    host = (request.host or "").split(":")[0]
    return (os.getenv("ARBITER_DEV_LOGIN") == "1" and not current_app.config.get("PRODUCTION")
            and host in ("localhost", "127.0.0.1"))


def start_session(user: dict) -> None:
    session.clear()
    session.permanent = True
    session["uid"] = user["id"]
    session["sv"] = int(user.get("session_version") or 0)
    session["csrf"] = secrets.token_urlsafe(32)


def load_user():
    """11 Dec (audit BUG-015): a session is a signed cookie, so the server can't delete it. Instead it carries the user's
    session version; signing out raises the version, and every older cookie (on any device, or a stolen copy) stops working.
    Costs nothing: the user's row is read here anyway."""
    uid = session.get("uid")
    g.user = people.get_user(g.db, uid) if uid else None
    if g.user and int(session.get("sv", 0)) != int(g.user.get("session_version") or 0):
        session.clear()
        g.user = None
    return g.user


def end_sessions(db, user_id: str) -> None:
    """Sign this person out everywhere: every cookie issued before now stops working."""
    db.run("UPDATE users SET session_version = session_version + 1 WHERE id = ?", (user_id,))


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not load_user():
            return redirect("/login?next=" + request.path)
        return view(*a, **kw)
    return wrapped


def founders_only(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not load_user():
            return redirect("/login")
        if not people.is_founder(g.user["email"]):
            abort(404)
        return view(*a, **kw)
    return wrapped
