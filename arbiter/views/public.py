"""Public pages, signing in and out, and choosing where to go."""
from __future__ import annotations

from urllib.parse import urlsplit

from flask import abort, flash, g, redirect, render_template, request, session

from .. import auth, people
from ..auth import login_required


def safe_next(target: str) -> str:
    parts = urlsplit(target or "")
    return target if target.startswith("/") and not target.startswith("//") and not parts.netloc else "/home"


def register(app):
    @app.get("/")
    def landing():
        auth.load_user()
        return render_template("landing.html")

    @app.get("/login")
    def login():
        if auth.load_user():
            return redirect("/home")
        try:
            auth.google_settings()
            google_ready = True
        except RuntimeError:
            google_ready = False
        return render_template("login.html", google_ready=google_ready, dev_login=auth.dev_login_allowed(),
                               next=safe_next(request.args.get("next", "")))

    @app.get("/auth/google")
    def google_start():
        try:
            return redirect(auth.google_login_url())
        except RuntimeError as exc:
            return render_template("message.html", title="Sign-in is not ready", text=str(exc)), 503

    @app.get("/auth/google/callback")
    def google_callback():
        if request.args.get("error"):
            return redirect("/login")
        try:
            ident = auth.google_identity(request.args.get("code", ""), request.args.get("state", ""))
        except (ValueError, RuntimeError) as exc:
            return render_template("message.html", title="We could not sign you in", text=str(exc), back="/login"), 400
        user = people.sign_in(g.db, ident["email"], ident["name"], ident["sub"], ident["picture"])
        auth.start_session(user)
        return redirect("/home")

    @app.post("/dev-login")
    def dev_login():
        if not auth.dev_login_allowed():
            abort(404)
        email = request.form.get("email", "").strip().lower()
        if not auth.EMAIL_RE.fullmatch(email):
            return redirect("/login")
        user = people.sign_in(g.db, email, request.form.get("name", ""))
        auth.start_session(user)
        return redirect(safe_next(request.form.get("next", "/home")))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect("/")

    @app.get("/home")
    @login_required
    def home():
        return redirect(people.roles_for(g.db, g.user).landing)

    @app.get("/choose")
    @login_required
    def choose():
        return render_template("choose.html", roles=people.roles_for(g.db, g.user))

    @app.get("/welcome")
    @login_required
    def welcome():
        return render_template("welcome.html", roles=people.roles_for(g.db, g.user), kinds=people.ORG_KINDS,
                               open_events=people.open_hackathons(g.db, g.user) if people.is_student(g.db, g.user) else [])

    @app.post("/organizations")
    @login_required
    def request_org():
        name = request.form.get("name", "").strip()
        if len(name) < 2:
            flash("Please give your organization's name.")
            return redirect("/welcome")
        judges = people.parse_judges(request.form.get("judges", ""))
        if not judges:
            flash("Please list at least one judge (name and email): judges belong to your organization.")
            return redirect("/welcome#organize")
        org = people.request_organization(g.db, g.user, name=name, kind=request.form.get("kind", "other"),
                                          website=request.form.get("website", ""), city=request.form.get("city", ""),
                                          contact_phone=request.form.get("phone", ""), about=request.form.get("about", ""),
                                          judges=judges)
        return redirect(f"/org/{org['slug']}")

    @app.post("/join")
    @login_required
    def join_event():
        code = request.form.get("code", "").strip().upper()
        event = g.db.one("SELECT e.name, e.slug FROM events e JOIN organizations o ON o.id = e.org_id "
                         "WHERE e.join_code = ? AND o.status = 'approved'", (code,))
        if not event:
            flash("That event code was not found. Check it with your organizers.")
            return redirect("/welcome")
        return redirect(f"/e/{event['slug']}/join")

    @app.get("/alive")
    def alive():
        """For a free pinger that keeps the host awake. Never touches the database, so the database can still sleep."""
        return {"ok": True}

    @app.get("/healthz")
    def healthz():
        g.db.value("SELECT 1 AS x")
        return {"ok": True}

    @app.errorhandler(500)
    def server_error(e):
        return render_template("message.html", title="Something went wrong on our side",
                               text="It's been noted. Please try again in a minute.", back="/home"), 500

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("message.html", title="Something was missing", text=getattr(e, "description", ""), back="/home"), 400

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("message.html", title="Not allowed", text=getattr(e, "description", ""), back="/home"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("message.html", title="Nothing here", text="This page does not exist, or it is not yours to see.",
                               back="/home"), 404
