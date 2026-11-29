"""The leaderboard page for participants (and the big screen at the prize ceremony), and the organizer's settings for it."""
from __future__ import annotations

import json

from flask import abort, flash, g, redirect, render_template, request

from .. import auth, board, people
from ..auth import login_required
from ..db import now

AFTER = ("results", "closed")


def register(app):
    def event_by_slug(slug):
        event = g.db.one("SELECT e.*, o.name AS org_name, o.slug AS org_slug FROM events e JOIN organizations o ON o.id = e.org_id "
                         "WHERE e.slug = ? AND o.status = 'approved'", (slug,))
        if not event or event["status"] in ("draft", "quote_requested", "quoted"):
            abort(404)
        return event

    def inside(event, user) -> bool:
        """Someone taking part in, running, judging or looking after this hackathon."""
        if not user:
            return False
        return bool(people.is_founder(user["email"])
                    or people.org_for_member(g.db, user["id"], event["org_slug"])
                    or people.event_for_judge(g.db, user["id"], event["slug"])
                    or people.team_for_student(g.db, user["id"], event["slug"]))

    @app.get("/e/<slug>/leaderboard")
    def event_leaderboard(slug):
        user = auth.load_user()
        event = event_by_slug(slug)
        conf = board.settings(event)
        after = event["status"] in AFTER
        if not (inside(event, user) or (after and conf["public"])):
            if not user:
                return redirect(f"/login?next=/e/{slug}/leaderboard")
            abort(404)
        data = {"stats": board.stats(g.db, event), "entrants": board.entrants(g.db, event)}
        if after:                                                  # only the published, final decision is ever ranked
            data["final"] = board.final(g.db, event)
        mine = people.team_for_student(g.db, user["id"], slug) if user else None
        screen = request.args.get("screen") == "1"
        return render_template("leaderboard/screen.html" if screen else "leaderboard/page.html", event=event, conf=conf, after=after,
                               mine=mine, tab="leaderboard", **data)

    @app.get("/org/<slug>/e/<event_slug>/leaderboard")
    @login_required
    def org_leaderboard(slug, event_slug):
        org = people.org_for_member(g.db, g.user["id"], slug)
        if not org or org["status"] != "approved":
            abort(404)
        event = g.db.one("SELECT * FROM events WHERE slug = ? AND org_id = ?", (event_slug, org["id"]))
        if not event:
            abort(404)
        return render_template("org/leaderboard.html", org=org, event=event, conf=board.settings(event), tab="leaderboard")

    @app.post("/org/<slug>/e/<event_slug>/leaderboard")
    @login_required
    def org_leaderboard_save(slug, event_slug):
        org = people.org_for_member(g.db, g.user["id"], slug)
        if not org or org["status"] != "approved":
            abort(404)
        event = g.db.one("SELECT * FROM events WHERE slug = ? AND org_id = ?", (event_slug, org["id"]))
        if not event:
            abort(404)
        conf = json.loads(event.get("settings") or "{}")
        conf["board"] = {"after": "winners" if request.form.get("after") == "winners" else "full",
                         "public": request.form.get("public") == "1"}
        g.db.update("events", {"id": event["id"]}, {"settings": json.dumps(conf), "updated_at": now()})
        g.db.audit("leaderboard_settings", g.user["email"], org_id=org["id"], event_id=event["id"], **conf["board"])
        flash("Saved.")
        return redirect(f"/org/{slug}/e/{event_slug}/leaderboard")
