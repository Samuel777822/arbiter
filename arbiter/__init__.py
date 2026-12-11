"""Arbiter: an AI judging assistant for hackathon organizers and judges. create_app() builds the Flask app."""
from __future__ import annotations

import os
import secrets
import time

from flask import Flask, abort, g, request, session

from . import db as dbmod


# 27 Nov: what a page may load. Our own files, Google's fonts, images over https (Google profile photos); scripts only from us
# (inline ones too: the pages use small inline scripts); nothing may frame us or send forms elsewhere.
SUPPORT_API_BASE = os.getenv("SUPPORT_API_BASE", "https://agentdaemon.xyz").strip().rstrip("/")
_SUPPORT_SRC = f" {SUPPORT_API_BASE}" if SUPPORT_API_BASE else ""
# 11 Dec (audit BUG-018): scripts run only from our own files or from a <script nonce="..."> this response wrote: an injected
# <script> or onclick= can't run. {nonce} is filled per response. Styles keep 'unsafe-inline' (300+ style= attributes; a
# style can't run code).
CSP = (f"default-src 'self'; script-src 'self'{{nonce}}{_SUPPORT_SRC}; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       f"font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https:; media-src 'self'; connect-src 'self'{_SUPPORT_SRC}; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    production = os.getenv("APP_ENV", "development").lower() == "production"
    secret = os.getenv("SECRET_KEY", "")
    if production and len(secret) < 32:
        raise RuntimeError("SECRET_KEY (32+ random characters) is required in production")
    app.config.update(
        SECRET_KEY=secret or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=production,
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 14,
        MAX_CONTENT_LENGTH=12 * 1024 * 1024,
        PRODUCTION=production,
    )
    if test_config:
        app.config.update(test_config)

    @app.before_request
    def _open_db_and_check_forms():
        g.t0 = time.perf_counter()
        if request.endpoint in ("alive", "static", "favicon"):
            return                                      # no database: a keep-awake ping must let the free database sleep
        try:
            g.db = dbmod.DB()
        except Exception as exc:                        # 11 Dec (audit BUG-028): no connection within 5 s, or the database is down
            if not _db_unavailable(exc):
                raise
            app.logger.warning("database unavailable: %s", type(exc).__name__)
            return _busy_page()
        if request.method == "GET":
            g.db.memo = {}                      # a page reads the same rows many times: one trip to the database each
        if request.method == "POST" and request.endpoint != "paytm_callback":    # Paytm signs its own post instead
            sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
            if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
                abort(403, "This form expired. Go back, refresh the page and try again.")
            from . import auth, limits
            if request.endpoint in limits.LIMITS:
                auth.load_user()
                if limits.too_many(request.endpoint):
                    abort(429)

    @app.teardown_request
    def _close_db(exc):
        db = g.pop("db", None)
        if db is not None:
            try:
                db.rollback() if exc else db.commit()
            finally:
                db.close()
            if not exc and request.method == "POST":
                from .engine import WAKE
                WAKE.set()                              # a form may have queued work: a resting worker starts at once

    def _db_unavailable(exc: Exception) -> bool:
        name = type(exc).__name__
        return name in ("PoolTimeout", "OperationalError", "TooManyConnections") or "psycopg" in type(exc).__module__

    def _busy_page():
        """A small page that needs no database: fail fast, so a database hiccup never holds every page thread for 30 s."""
        from markupsafe import escape
        body = ("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
                "<title>One moment · Arbiter</title><body style=\"font-family:system-ui,sans-serif;background:#0b0a0c;color:#f3eee9;"
                "display:grid;place-items:center;min-height:100vh;margin:0\"><main style=\"max-width:30rem;padding:2rem\">"
                "<h1 style=\"font-weight:600\">Arbiter is very busy for a moment.</h1><p>Nothing you saved is lost. Please try again "
                f"in a few seconds.</p><p><a style=\"color:#ff4d63\" href=\"{escape(request.path)}\">Try again</a></p></main>")
        return body, 503, {"Retry-After": "5", "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}

    def _show_timing() -> bool:
        """11 Dec (audit BUG-023): the page's database time and query count are for us, not the public: shown on a laptop,
        and in production only to founders (so we can still measure the live site)."""
        if not production:
            return True
        me = getattr(g, "user", None)
        if not me:
            return False
        from .people import is_founder
        return is_founder(me.get("email", ""))

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        nonce = getattr(g, "csp_nonce", "")
        resp.headers.setdefault("Content-Security-Policy", CSP.replace("{nonce}", f" 'nonce-{nonce}'" if nonce else ""))
        if production:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.endpoint == "static":
            # 29 Nov: static files were sent "no-cache", so every click re-asked the server for the stylesheet, fonts and art.
            # A versioned link (?v=) never changes, so browsers and Cloudflare keep it a year; the rest for a day.
            resp.headers["Cache-Control"] = ("public, max-age=31536000, immutable" if request.args.get("v")
                                             else "public, max-age=86400")
        elif hasattr(g, "t0") and _show_timing():
            total = (time.perf_counter() - g.t0) * 1000
            resp.headers["Server-Timing"] = (f'db;dur={getattr(g, "db_ms", 0.0):.0f};desc="{getattr(g, "db_n", 0)} queries", '
                                             f"app;dur={total:.0f}")
        return resp

    @app.context_processor
    def _template_helpers():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        from .wayfinding import place
        here = place(None if getattr(g, "error_page", False) else request.endpoint, request.view_args)   # error pages claim no role
        me = getattr(g, "user", None)
        if me and not here["back"] and request.endpoint not in ("landing", "portal", "choose"):
            try:
                from .people import roles_for
                if len(roles_for(g.db, me).items) > 1:
                    here["back"] = {"label": "All your places", "url": "/choose"}
            except Exception:                                    # wayfinding must never break a page
                pass
        if not getattr(g, "csp_nonce", ""):
            g.csp_nonce = secrets.token_urlsafe(16)     # a new one for every page: a script copied from an old page won't run
        return {
            "csp_nonce": g.csp_nonce,
            "csrf": session["csrf"],
            "me": me,
            "here": here,
            # 11 Dec (audit BUG-025): the support widget and analytics beacon run on the live site only, never on a laptop,
            # a test server or an audit (ARBITER_SUPPORT_WIDGET=1 turns them on elsewhere, to try the widget)
            "support_api_base": SUPPORT_API_BASE if (production or os.getenv("ARBITER_SUPPORT_WIDGET") == "1") else "",
        }

    import json as _json

    @app.template_filter("fromjson")
    def _fromjson(text):
        try:
            return _json.loads(text or "[]")
        except ValueError:
            return []

    @app.template_filter("when")
    def _when(local):
        from .clock import pretty
        return pretty(local or "")

    @app.template_filter("rupees")
    def _rupees(value):
        return f"₹{int(round(float(value or 0))):,}"

    from functools import lru_cache
    import re as _re
    from markupsafe import Markup

    @lru_cache(maxsize=8)
    def _svg_symbol(filename: str, symbol_id: str) -> Markup:
        """An SVG file from static/art as a sprite <symbol> (read once per process), e.g. the Arbiter wordmark."""
        path = os.path.join(app.static_folder or "", "art", filename)
        with open(path, encoding="utf-8") as fh:
            svg = fh.read()
        box = _re.search(r'viewBox="([^"]+)"', svg)
        inner = _re.sub(r"^.*?<svg[^>]*>|</svg>\s*$", "", svg, flags=_re.S)
        return Markup(f'<symbol id="{symbol_id}" viewBox="{box.group(1) if box else "0 0 100 100"}">{inner}</symbol>')

    @lru_cache(maxsize=8)
    def _svg_viewbox(filename: str) -> str:
        with open(os.path.join(app.static_folder or "", "art", filename), encoding="utf-8") as fh:
            box = _re.search(r'viewBox="([^"]+)"', fh.read(600))
        return box.group(1) if box else "0 0 100 100"

    import math as _math
    app.jinja_env.globals.update(svg_symbol=_svg_symbol, svg_viewbox=_svg_viewbox, cos=_math.cos, sin=_math.sin)  # cos/sin: the radar chart

    from . import railnav as _railnav

    @app.template_filter("keyword")
    def _keyword(name):
        """The word that names a criterion best, for small chart labels: "Fits the brief" → "brief", "It works" → "works"."""
        words = [w for w in _re.findall(r"[A-Za-z]+", str(name or "")) if w.lower() not in ("and", "the", "of", "it", "its", "for")]
        return (max(words, key=len) if words else str(name or ""))[:12]

    @app.template_filter("railnav")
    def _railnav_filter(nav_html, phone=False):
        return _railnav.render(nav_html, phone=phone)

    from .views import register
    register(app)
    return app
