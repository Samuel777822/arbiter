"""Public pages, kept forever: the gallery of an event's projects and each project's permanent page. Only what teams chose
to show: never code, private answers, scores, flags or contact details. Visible once results are published."""
from __future__ import annotations

import io
import json

from flask import abort, g, render_template, send_file

from .. import auth, engine, files, teams as tm
from ..db import DB

PUBLIC_STATUSES = ("results", "closed")


def public_event(db: DB, slug: str) -> dict:
    event = db.one("SELECT e.*, o.name AS org_name, o.slug AS org_slug FROM events e JOIN organizations o ON o.id = e.org_id "
                   "WHERE e.slug = ? AND o.status != 'suspended'", (slug,))
    if not event or event["status"] not in PUBLIC_STATUSES:
        abort(404)
    return event


def card(db: DB, event: dict, t: dict) -> dict:
    browser = engine.get_facts(db, t["id"], "browser")
    repo = engine.get_facts(db, t["id"], "repo")
    awards = [a["label"] for a in db.all("SELECT label FROM awards WHERE event_id = ? AND team_id = ? ORDER BY created_at", (event["id"], t["id"]))]
    track = db.one("SELECT name FROM tracks WHERE id = ?", (t["track_id"],)) if t["track_id"] else None
    return {**t, "awards": awards, "has_shot": bool((browser.get("screens") or {}).get("desktop")), "stack": repo.get("stack", [])[:6],
            "track_name": (track or {}).get("name", "")}


def register(app):
    @app.get("/g/<slug>")
    def gallery(slug):
        auth.load_user()
        event = public_event(g.db, slug)
        teams = g.db.all("SELECT * FROM teams WHERE event_id = ? AND gallery_visible = 1 AND status = 'active' ORDER BY name", (event["id"],))
        cards = sorted((card(g.db, event, t) for t in teams), key=lambda c: (not c["awards"], c["name"].lower()))
        return render_template("public/gallery.html", event=event, cards=cards)

    @app.get("/p/<slug>/<team_slug>")
    def project_page(slug, team_slug):
        auth.load_user()
        event = public_event(g.db, slug)
        t = g.db.one("SELECT * FROM teams WHERE event_id = ? AND slug = ? AND gallery_visible = 1", (event["id"], team_slug))
        if not t:
            abort(404)
        public_answers = []
        for f in g.db.all("SELECT f.*, p.position AS ppos FROM form_fields f JOIN phases p ON p.id = f.phase_id WHERE f.event_id = ? "
                          "AND f.public = 1 AND f.type IN ('long_text', 'short_text', 'chips', 'video_url', 'url') ORDER BY p.position, f.position",
                          (event["id"],)):
            sub = g.db.one("SELECT id FROM submissions WHERE team_id = ? AND phase_id = ?", (t["id"], f["phase_id"]))
            value = tm.answers(g.db, sub["id"]).get(f["id"], "") if sub else ""
            if value and value != "[]" and f["key"] not in ("limitations",):
                if f["type"] == "chips":
                    value = ", ".join(json.loads(value))
                public_answers.append({"label": f["label"], "value": value, "type": f["type"]})
        members = [{"name": m["name"] or m["email"].split("@")[0], "github": m["github_username"]} for m in tm.members(g.db, t["id"])]
        return render_template("public/project.html", event=event, c=card(g.db, event, t), members=members, answers=public_answers)

    @app.get("/g/<slug>/shot/<team_id>.png")
    def gallery_shot(slug, team_id):
        event = public_event(g.db, slug)
        t = g.db.one("SELECT * FROM teams WHERE id = ? AND event_id = ? AND gallery_visible = 1", (team_id, event["id"]))
        if not t:
            abort(404)
        key = (engine.get_facts(g.db, t["id"], "browser").get("screens") or {}).get("desktop")
        data = files.get(g.db, key)
        if data is None:
            abort(404)
        return send_file(io.BytesIO(data), mimetype=files.image_mime(data), max_age=86400)
