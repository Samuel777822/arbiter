"""Public pages, signing in and out, and choosing where to go."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from flask import abort, flash, g, redirect, render_template, request, session

from .. import auth, people
from ..auth import login_required


def safe_next(target: str) -> str:
    target = target or ""
    parts = urlsplit(target)
    bad = "\\" in target or any(ord(ch) < 32 for ch in target)          # "/\\evil.com" is read as "//evil.com" by browsers
    return target if target.startswith("/") and not target.startswith("//") and not parts.netloc and not bad else "/home"


def register(app):
    @app.get("/")
    def landing():
        """2 Dec (boss + co-founder): Arbiter's own page is the home again. The TechGates portal (Arbiter, Incident Agent,
        GateHub on one page) confused people; it moves to agentdaemon.xyz, and Arbiter shows short notes about them."""
        auth.load_user()
        return render_template("landing.html")

    @app.get("/arbiter")
    def landing_old():
        return redirect("/", code=301)                       # old links and shared URLs keep working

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
        if session.get("uid"):
            auth.end_sessions(g.db, session["uid"])       # 11 Dec (audit BUG-015): a copied cookie dies with this sign-out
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
                               mine=people.my_hackathons(g.db, g.user))

    KIND_LABELS = {"college": "College or university", "company": "Company", "community": "Community or club",
                   "government": "Government body", "other": "Something else"}
    JUDGE_FIELDS = ("name", "email", "title", "affiliation", "expertise", "linkedin")
    EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

    def organize_page(form, judges, status=200):
        return render_template("organize.html", form=form, judges=judges, kinds=people.ORG_KINDS, kind_labels=KIND_LABELS), status

    @app.get("/organize")
    @login_required
    def organize():
        """Its own clean page: the organization, the organizer, and each judge in detail (one by default, add more)."""
        try:
            boxes = max(1, min(20, int(request.args.get("judges", "1"))))
        except ValueError:
            boxes = 1
        return organize_page({}, [dict.fromkeys(JUDGE_FIELDS, "") for _ in range(boxes)])

    @app.post("/organizations")
    @login_required
    def request_org():
        f = {k: request.form.get(k, "").strip() for k in ("name", "kind", "city", "website", "about", "contact_name", "contact_role", "phone")}
        f["co_emails"] = [e.strip().lower() for e in request.form.getlist("co_email") if e.strip()][:20]
        detailed = "judge_email" in request.form                      # the /organize page; the short form sends 'judges' text
        if detailed:
            cols = {k: request.form.getlist(f"judge_{k}") for k in JUDGE_FIELDS}
            rows = [{k: (cols[k][i].strip() if i < len(cols[k]) else "") for k in JUDGE_FIELDS} for i in range(len(cols["email"]))]
            rows = [r for r in rows if any(r.values())]
            for r in rows:
                r["email"] = r["email"].lower()
        else:
            rows = people.parse_judges(request.form.get("judges", ""))
        problems = []
        if len(f["name"]) < 2:
            problems.append("Please give your organization's name.")
        if detailed:
            if not f["city"]:
                problems.append("Please give your city.")
            if not f["contact_name"]:
                problems.append("Please give your full name.")
            if len(re.sub(r"\D", "", f["phone"])) < 8:
                problems.append("Please give a WhatsApp number we can reach you on.")
            seen = set()
            for i, r in enumerate(rows, 1):
                if not EMAIL.fullmatch(r["email"]):
                    problems.append(f"Judge {i}: please give a valid email.")
                elif r["email"] in seen:
                    problems.append(f"Judge {i}: {r['email']} is listed twice.")
                seen.add(r["email"])
                if not r["name"]:
                    problems.append(f"Judge {i}: please give their full name.")
                if not r["title"]:
                    problems.append(f"Judge {i}: please give their qualification or title.")
            for e in f["co_emails"]:
                if not EMAIL.fullmatch(e):
                    problems.append(f"Other organizers: {e} is not an email address.")
        if not rows:
            problems.append("Please add at least one judge (name and email): judges belong to your organization.")
        if problems:
            for p in problems:
                flash(p)
            if detailed:
                return organize_page(f, rows or [dict.fromkeys(JUDGE_FIELDS, "")], 400)
            return redirect("/welcome#organize")
        org = people.request_organization(g.db, g.user, name=f["name"], kind=f["kind"] or "other", website=f["website"],
                                          city=f["city"], contact_phone=f["phone"], about=f["about"], judges=rows,
                                          contact_name=f["contact_name"], contact_role=f["contact_role"])
        for e in f["co_emails"]:
            if e != g.user["email"].lower():
                people.invite_co_organizer(g.db, org, e, g.user)
        return redirect(f"/org/{org['slug']}")

    @app.post("/join")
    @login_required
    def join_event():
        code = request.form.get("code", "").strip().upper()
        event = g.db.one("SELECT e.name, e.slug FROM events e JOIN organizations o ON o.id = e.org_id "
                         "WHERE e.join_code = ? AND o.status = 'approved'", (code,))
        team_code = "".join(ch for ch in request.form.get("team", "").upper() if ch.isalnum())[:8]
        if not event:
            flash("That code was not found. Check it with your organizers.")
            return redirect(f"/e/{request.form.get('back_slug')}/join?team={team_code}" if request.form.get("back_slug", "").replace("-", "").isalnum() else "/welcome")
        from flask import session
        ok = [x for x in session.get("event_ok", []) if x != event["slug"]][-9:] + [event["slug"]]
        session["event_ok"] = ok                       # this person entered this hackathon's code (27 Nov: the only way in)
        return redirect(f"/e/{event['slug']}/join" + (f"?team={team_code}" if team_code else ""))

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
        g.error_page = True
        return render_template("message.html", title="Something went wrong on our side",
                               text="It's been noted. Please try again in a minute.", back="/home"), 500

    @app.errorhandler(400)
    def bad_request(e):
        g.error_page = True
        return render_template("message.html", title="Something was missing", text=getattr(e, "description", ""), back="/home"), 400

    @app.errorhandler(403)
    def forbidden(e):
        g.error_page = True
        return render_template("message.html", title="Not allowed", text=getattr(e, "description", ""), back="/home"), 403

    @app.errorhandler(429)
    def too_many(e):
        g.error_page = True
        return render_template("message.html", title="Please wait a few minutes",
                               text="That was tried many times in a short while. Wait a few minutes and try again.", back="/home"), 429

    @app.errorhandler(404)
    def not_found(e):
        g.error_page = True
        return render_template("message.html", title="Nothing here", text="This page does not exist, or it is not yours to see.",
                               back="/home"), 404
