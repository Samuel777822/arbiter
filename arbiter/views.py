"""Pages. Each role has its own home; everything a page shows is reached through the signed-in person's memberships."""
from __future__ import annotations

from urllib.parse import urlsplit

from flask import abort, flash, g, redirect, render_template, request, url_for

from . import auth, people
from .auth import founders_only, login_required


def _safe_next(target: str) -> str:
    parts = urlsplit(target or "")
    return target if target.startswith("/") and not target.startswith("//") and not parts.netloc else "/home"


def register(app):
    # ------------------------------------------------------------ public
    @app.get("/")
    def landing():
        auth.load_user()
        return render_template("landing.html")

    @app.get("/login")
    def login():
        if auth.load_user():
            return redirect("/home")
        google_ready = True
        try:
            auth.google_settings()
        except RuntimeError:
            google_ready = False
        return render_template("login.html", google_ready=google_ready, dev_login=auth.dev_login_allowed(),
                               next=_safe_next(request.args.get("next", "")))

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
        return redirect(_safe_next(request.form.get("next", "/home")))

    @app.post("/logout")
    def logout():
        from flask import session
        session.clear()
        return redirect("/")

    # ------------------------------------------------------------ after sign-in: where do I go?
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
        return render_template("welcome.html", roles=people.roles_for(g.db, g.user), kinds=people.ORG_KINDS)

    @app.post("/organizations")
    @login_required
    def request_org():
        name = request.form.get("name", "").strip()
        if len(name) < 2:
            flash("Please give your organization's name.")
            return redirect("/welcome")
        org = people.request_organization(g.db, g.user, name=name, kind=request.form.get("kind", "other"),
                                          website=request.form.get("website", ""), city=request.form.get("city", ""),
                                          contact_phone=request.form.get("phone", ""), about=request.form.get("about", ""))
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
        return render_template("message.html", title=event["name"],
                               text="You found the event. Creating and joining teams opens in the next build step.", back="/home")

    # ------------------------------------------------------------ founders
    @app.get("/founders")
    @founders_only
    def founders():
        orgs = g.db.all("SELECT o.*, (SELECT COUNT(*) FROM events e WHERE e.org_id = o.id) AS events, "
                        "(SELECT COUNT(*) FROM teams t JOIN events e ON e.id = t.event_id WHERE e.org_id = o.id) AS teams "
                        "FROM organizations o ORDER BY CASE o.status WHEN 'pending' THEN 0 ELSE 1 END, o.created_at DESC")
        totals = {"orgs": len(orgs), "pending": sum(o["status"] == "pending" for o in orgs),
                  "events": g.db.value("SELECT COUNT(*) AS n FROM events", default=0),
                  "teams": g.db.value("SELECT COUNT(*) AS n FROM teams", default=0),
                  "spent": g.db.value("SELECT COALESCE(SUM(cost_paise), 0) AS n FROM agent_runs", default=0)}
        return render_template("founders.html", orgs=orgs, totals=totals)

    @app.post("/founders/org/<org_id>/status")
    @founders_only
    def founders_org_status(org_id):
        status = request.form.get("status", "")
        if status not in ("approved", "suspended"):
            abort(400)
        if not g.db.one("SELECT id FROM organizations WHERE id = ?", (org_id,)):
            abort(404)
        people.set_org_status(g.db, org_id, status, g.user["email"])
        return redirect("/founders")

    # ------------------------------------------------------------ organizers
    def _my_org(slug):
        org = people.org_for_member(g.db, g.user["id"], slug)
        if not org:
            abort(404)
        return org

    @app.get("/org/<slug>")
    @login_required
    def org_home(slug):
        org = _my_org(slug)
        events = g.db.all("SELECT e.*, (SELECT COUNT(*) FROM teams t WHERE t.event_id = e.id) AS teams "
                          "FROM events e WHERE e.org_id = ? ORDER BY e.created_at DESC", (org["id"],))
        return render_template("org_home.html", org=org, events=events)

    @app.post("/org/<slug>/events")
    @login_required
    def org_new_event(slug):
        org = _my_org(slug)
        if org["status"] != "approved":
            abort(403, "Your organization is waiting for approval.")
        name = request.form.get("name", "").strip()
        if len(name) < 3:
            flash("Please give the hackathon a name.")
            return redirect(f"/org/{slug}")
        event = people.create_event(g.db, org, g.user, name=name)
        return redirect(f"/org/{slug}/e/{event['slug']}")

    @app.get("/org/<slug>/e/<event_slug>")
    @login_required
    def org_event(slug, event_slug):
        org = _my_org(slug)
        event = g.db.one("SELECT * FROM events WHERE slug = ? AND org_id = ?", (event_slug, org["id"]))
        if not event:
            abort(404)
        judges = g.db.all("SELECT * FROM event_judges WHERE event_id = ? ORDER BY created_at", (event["id"],))
        return render_template("org_event.html", org=org, event=event, judges=judges)

    @app.post("/org/<slug>/e/<event_slug>/judges")
    @login_required
    def org_invite_judge(slug, event_slug):
        org = _my_org(slug)
        event = g.db.one("SELECT * FROM events WHERE slug = ? AND org_id = ?", (event_slug, org["id"]))
        if not event:
            abort(404)
        email = request.form.get("email", "").strip().lower()
        if not auth.EMAIL_RE.fullmatch(email):
            flash("That does not look like an email address.")
        else:
            people.invite_judge(g.db, event, email, name=request.form.get("name", ""), invited_by=g.user["email"])
            g.db.audit("judge_invited", g.user["email"], org_id=org["id"], event_id=event["id"], judge=email)
        return redirect(f"/org/{slug}/e/{event_slug}")

    # ------------------------------------------------------------ judges and students (their full pages come in later steps)
    @app.get("/judge/<event_slug>")
    @login_required
    def judge_home(event_slug):
        event = people.event_for_judge(g.db, g.user["id"], event_slug)
        if not event:
            abort(404)
        return render_template("judge_home.html", event=event)

    @app.get("/e/<event_slug>/team")
    @login_required
    def team_home(event_slug):
        team = people.team_for_student(g.db, g.user["id"], event_slug)
        if not team:
            abort(404)
        return render_template("team_home.html", team=team)

    # ------------------------------------------------------------ errors in the same calm style
    @app.errorhandler(403)
    def forbidden(e):
        return render_template("message.html", title="Not allowed", text=getattr(e, "description", ""), back="/home"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("message.html", title="Nothing here", text="This page does not exist, or it is not yours to see.",
                               back="/home"), 404
