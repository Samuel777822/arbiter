"""The team space. Joining, the project page and submissions come in milestone 4."""
from __future__ import annotations

from flask import abort, g, render_template

from .. import people
from ..auth import login_required


def register(app):
    @app.get("/e/<event_slug>/team")
    @login_required
    def team_home(event_slug):
        team = people.team_for_student(g.db, g.user["id"], event_slug)
        if not team:
            abort(404)
        return render_template("team_home.html", team=team)
