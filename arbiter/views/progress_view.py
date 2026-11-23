"""The live judging progress board, for founders, organizers and judges of one hackathon. The page asks for fresh rows every
5 seconds and sends the fingerprint of what it shows; when nothing changed the answer is 204 with no body (Agent Daemon's
trick), so an open tab costs almost nothing."""
from __future__ import annotations

import hashlib

from flask import Response, abort, g, render_template, request

from .. import people, progress
from ..auth import login_required


def viewer(db, user, slug):
    """(event, role, org) for whoever may watch: a founder, a member of the event's approved organization, or its judge."""
    event = db.one("SELECT e.*, o.slug AS org_slug, o.status AS org_status FROM events e JOIN organizations o ON o.id = e.org_id "
                   "WHERE e.slug = ?", (slug,))
    if not event:
        return None, "", None
    if people.is_founder(user["email"]):
        return event, "founder", None
    if event["org_status"] == "approved":
        org = people.org_for_member(db, user["id"], event["org_slug"])
        if org:
            return event, "organizer", org
    if people.event_for_judge(db, user["id"], slug):
        return event, "judge", None
    return None, "", None


BACK = {"founder": ("Engine health", "/founders/health"), "organizer": ("All teams", "/org/{org}/e/{slug}/teams"),
        "judge": ("The ranking", "/judge/{slug}")}
LABEL = {"founder": "Founder console", "organizer": "Organizer view", "judge": "Judge view"}


def register(app):
    def load(slug):
        event, role, org = viewer(g.db, g.user, slug)
        if not event:
            abort(404)
        return event, role, org

    def render_board(event, role):
        return render_template("progress/_board.html", b=progress.board(g.db, event), event=event, money=role != "judge")

    @app.get("/progress/<slug>")
    @login_required
    def progress_page(slug):
        event, role, org = load(slug)
        label, url = BACK[role]
        here = {"art": "seal", "role": role, "role_label": LABEL[role],
                "back": {"label": label, "url": url.format(org=event["org_slug"], slug=slug)}}
        return render_template("progress/page.html", event=event, role=role, org=org, board_html=render_board(event, role),
                               here=here, tab="progress", ftab="progress")

    @app.get("/progress/<slug>/live")
    @login_required
    def progress_live(slug):
        event, role, _org = load(slug)
        html = render_board(event, role)
        digest = hashlib.sha1(html.encode("utf-8")).hexdigest()[:16]
        if request.headers.get("X-Live-Hash") == digest:
            return Response(b"", 204, headers={"X-Live-Hash": digest, "Cache-Control": "no-store"})
        return Response(html, 200, mimetype="text/html", headers={"X-Live-Hash": digest, "Cache-Control": "no-store"})
