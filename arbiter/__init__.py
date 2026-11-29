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
CSP = (f"default-src 'self'; script-src 'self' 'unsafe-inline'{_SUPPORT_SRC}; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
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
        if request.endpoint in ("alive", "static"):
            return                                      # no database: a keep-awake ping must let the free database sleep
        g.db = dbmod.DB()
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

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        resp.headers.setdefault("Content-Security-Policy", CSP)
        if production:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.endpoint == "static":
            # 29 Nov: static files were sent "no-cache", so every click re-asked the server for the stylesheet, fonts and art.
            # A versioned link (?v=) never changes, so browsers and Cloudflare keep it a year; the rest for a day.
            resp.headers["Cache-Control"] = ("public, max-age=31536000, immutable" if request.args.get("v")
                                             else "public, max-age=86400")
        elif hasattr(g, "t0"):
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
        return {
            "csrf": session["csrf"],
            "me": me,
            "here": here,
            "support_api_base": os.getenv("SUPPORT_API_BASE", "https://agentdaemon.xyz").strip().rstrip("/"),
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

    from .views import register
    register(app)
    return app
