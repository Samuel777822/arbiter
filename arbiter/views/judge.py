"""The judging room. Its full pages (overview, team reports, scoring) come in milestone 7."""
from __future__ import annotations

from flask import abort, g, render_template

from .. import people
from ..auth import login_required


def register(app):
    @app.get("/judge/<event_slug>")
    @login_required
    def judge_home(event_slug):
        event = people.event_for_judge(g.db, g.user["id"], event_slug)
        if not event:
            abort(404)
        return render_template("judge_home.html", event=event)
