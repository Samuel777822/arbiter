"""The live judging progress board, for founders, organizers and judges of one hackathon. The page asks for fresh rows every
5 seconds and sends the fingerprint of what it shows; when nothing changed the answer is 204 with no body (Agent Daemon's
trick), so an open tab costs almost nothing."""
from __future__ import annotations

import hashlib
import json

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
    if people.team_for_student(db, user["id"], slug):
        return event, "student", None                     # students get a calm message, never the board
    return None, "", None


BACK = {"founder": ("Engine health", "/founders/health"), "organizer": ("All teams", "/org/{org}/e/{slug}/teams"),
        "judge": ("The ranking", "/judge/{slug}")}
LABEL = {"founder": "Founder console", "organizer": "Organizer view", "judge": "Judge view"}


def register(app):
    def load(slug):
        event, role, org = viewer(g.db, g.user, slug)
        if not event:
            abort(404)
        # 29 Nov: someone who organizes and also judges, arriving from the judging room, sees the judge's menu and view
        if role in ("organizer", "founder") and request.args.get("as") == "judge" and people.event_for_judge(g.db, g.user["id"], slug):
            role, org = "judge", None
        return event, role, org

    def when(event, b):
        """The start time in the event's own clock, how long ago, and (when finished) how long it took."""
        from datetime import datetime, timedelta
        from .. import clock
        raw = progress.started_at(g.db, event)
        if not raw:
            return {}
        try:
            start = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return {}
        tz = clock.tz(event.get("timezone") or "Asia/Kolkata")
        mins = int((clock.utcnow() - start).total_seconds() // 60)
        out = {"started": start.astimezone(tz).strftime("%H:%M"), "ago": "just now" if mins < 1 else progress.say_minutes(mins) + " ago"}
        if b["eta"] and not b["finished"]:
            out["ready_by"] = (clock.utcnow() + timedelta(seconds=b["eta"]["seconds"])).astimezone(tz).strftime("%H:%M")
        if b["finished"]:
            done = json.loads(event.get("settings") or "{}").get("reports_ready", "")
            try:
                took = int((datetime.fromisoformat(done.replace("Z", "+00:00")) - start).total_seconds() // 60)
                out["took"] = progress.say_minutes(max(1, took))
                out["ago"] = ""
            except ValueError:
                pass
        return out

    def render_board(event, role):
        b = progress.board(g.db, event)
        return render_template("progress/_board.html", b=b, event=event, role=role, ppl=progress.people(g.db, event),
                               when=when(event, b), plain=progress.PLAIN,
                               d=progress.founder_details(g.db, event) if role == "founder" else {})

    @app.get("/progress/<slug>")
    @login_required
    def progress_page(slug):
        event, role, org = load(slug)
        if role == "student":
            return render_template("progress/student.html", event=event,
                                   here={"art": "emblem", "role": "team", "role_label": "Team view",
                                         "back": {"label": "Your team", "url": f"/e/{slug}/team"}})
        label, url = BACK[role]
        here = {"art": "seal", "role": role, "role_label": LABEL[role],
                "back": {"label": label, "url": url.format(org=event["org_slug"], slug=slug)}}
        return render_template("progress/page.html", event=event, role=role, org=org, board_html=render_board(event, role),
                               here=here, tab="progress", ftab="progress")

    @app.get("/progress/<slug>/live")
    @login_required
    def progress_live(slug):
        event, role, _org = load(slug)
        if role == "student":
            abort(404)
        html = render_board(event, role)
        digest = hashlib.sha1(html.encode("utf-8")).hexdigest()[:16]
        if request.headers.get("X-Live-Hash") == digest:
            return Response(b"", 204, headers={"X-Live-Hash": digest, "Cache-Control": "no-store"})
        return Response(html, 200, mimetype="text/html", headers={"X-Live-Hash": digest, "Cache-Control": "no-store"})
