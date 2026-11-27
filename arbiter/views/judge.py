"""The judging room: the recommended teams, every team's report, flags, and the judge's own scores."""
from __future__ import annotations

import io

from flask import abort, flash, g, redirect, render_template, request, send_file

from .. import events as ev, files, people, ranking, reports
from ..auth import login_required
from ..db import new_id, now


def register(app):
    def room(slug, scoring=False):
        """The hackathon's judging room. Its judges score in it; its organizers (and founders) see exactly what the judges see
        (27 Nov), but only judges can score."""
        event = people.event_for_judge(g.db, g.user["id"], slug)
        if event:
            g.as_judge = True
            return event
        if not scoring:
            event = g.db.one("SELECT e.*, o.slug AS org_slug FROM events e JOIN organizations o ON o.id = e.org_id WHERE e.slug = ?", (slug,))
            if event and people.org_for_member(g.db, g.user["id"], event["org_slug"]):
                g.as_judge = False
                return event
        abort(404)

    def team_in(event, team_slug):
        team = g.db.one("SELECT * FROM teams WHERE event_id = ? AND slug = ?", (event["id"], team_slug))
        if not team:
            abort(404)
        return team

    def my_scored(event):
        return {r["team_id"] for r in g.db.all("SELECT DISTINCT team_id FROM judge_scores WHERE event_id = ? AND judge_email = ?",
                                                (event["id"], g.user["email"]))}

    @app.get("/judge/<slug>")
    @login_required
    def judge_home(slug):
        event = room(slug)
        return render_template("judge/home.html", event=event, o=reports.overview(g.db, event), room=reports.room(g.db, event),
                               scored=my_scored(event), mine=reports.judge_totals(g.db, event, g.user["email"]), tab="home")

    @app.get("/judge/<slug>/compare")
    @login_required
    def judge_compare(slug):
        """Two teams side by side: what they are, Arbiter's six answers, every score (Arbiter's and yours), strengths and concerns."""
        from .. import writer
        event = room(slug)
        teams = g.db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active' ORDER BY name", (event["id"],))
        setup = ev.load(g.db, event)
        mine = reports.judge_totals(g.db, event, g.user["email"])
        picked = []
        for key in ("a", "b"):
            t = next((x for x in teams if x["slug"] == request.args.get(key, "")), None)
            if t:
                v = reports.team_view(g.db, event, t)
                scores = {r["criterion_id"]: r["score"] for r in g.db.all(
                    "SELECT criterion_id, score FROM judge_scores WHERE event_id = ? AND team_id = ? AND judge_email = ?",
                    (event["id"], t["id"], g.user["email"]))}
                picked.append({"team": t, "v": v, "s": writer.story_of(g.db, t["id"]), "mine": scores, "my_total": mine.get(t["id"])})
        return render_template("judge/compare.html", event=event, teams=teams, picked=picked, criteria=setup["criteria"],
                               a=request.args.get("a", ""), b=request.args.get("b", ""), tab="compare")

    @app.get("/judge/<slug>/teams")
    @login_required
    def judge_teams(slug):
        event = room(slug)
        q = request.args.get("q", "").strip()[:80]
        return render_template("judge/teams.html", event=event, rows=reports.all_teams(g.db, event, q), q=q, scored=my_scored(event),
                               tab="teams", title="All teams", flags_only=False)

    @app.get("/judge/<slug>/flags")
    @login_required
    def judge_flags(slug):
        event = room(slug)
        rows = [r for r in reports.all_teams(g.db, event) if r["flags"]]
        return render_template("judge/teams.html", event=event, rows=rows, q="", scored=my_scored(event), tab="flags",
                               title="Flags to look at", flags_only=True)

    @app.get("/judge/<slug>/t/<team_slug>")
    @login_required
    def judge_team(slug, team_slug):
        event = room(slug)
        team = team_in(event, team_slug)
        view = reports.team_view(g.db, event, team)
        done = my_scored(event)
        order = [r["team"] for r in ranking.tiers(g.db, event)["all"]]
        nxt = next((t for t in order if t["id"] not in done and t["id"] != team["id"]), None)
        return render_template("judge/team.html", event=event, v=view, scored=team["id"] in done, tab="team", next_team=nxt,
                               criteria=g.db.all("SELECT * FROM criteria WHERE event_id = ? ORDER BY position", (event["id"],)),
                               mine={r["criterion_id"]: r for r in g.db.all(
                                   "SELECT * FROM judge_scores WHERE event_id = ? AND team_id = ? AND judge_email = ?",
                                   (event["id"], team["id"], g.user["email"]))})

    @app.post("/judge/<slug>/t/<team_slug>/score")
    @login_required
    def judge_score(slug, team_slug):
        event = room(slug, scoring=True)
        team = team_in(event, team_slug)
        if event["status"] in ("results", "closed"):
            abort(403, "Results are out; scores can no longer change.")
        for c in g.db.all("SELECT * FROM criteria WHERE event_id = ?", (event["id"],)):
            raw = request.form.get(f"s_{c['id']}", "")
            if raw == "":
                continue
            try:
                value = max(0, min(10, int(raw)))
            except ValueError:
                continue
            note = request.form.get(f"n_{c['id']}", "").strip()[:1000]
            old = g.db.one("SELECT id FROM judge_scores WHERE event_id = ? AND team_id = ? AND judge_email = ? AND criterion_id = ?",
                           (event["id"], team["id"], g.user["email"], c["id"]))
            if old:
                g.db.update("judge_scores", {"id": old["id"]}, {"score": value, "note": note, "updated_at": now()})
            else:
                g.db.insert("judge_scores", {"id": new_id(), "event_id": event["id"], "team_id": team["id"], "judge_email": g.user["email"],
                                             "criterion_id": c["id"], "score": value, "note": note, "created_at": now(), "updated_at": now()})
        flash("Your scores are saved.")
        return redirect(f"/judge/{slug}/t/{team_slug}#score")

    @app.post("/judge/<slug>/move")
    @login_required
    def judge_move(slug):
        event = room(slug)
        return move_team(g.db, event, request.form, g.user["email"], "judge", f"/judge/{slug}")

    @app.get("/screens/<team_id>/<view>")
    @login_required
    def screen(team_id, view):
        team = g.db.one("SELECT * FROM teams WHERE id = ?", (team_id,))
        if not team or view not in ("desktop", "mobile") or not reports.can_view_team(g.db, g.user["id"], team):
            abort(404)
        from .. import engine
        key = (engine.get_facts(g.db, team_id, "browser").get("screens") or {}).get(view)
        data = files.get(g.db, key)
        if data is None:
            abort(404)
        return send_file(io.BytesIO(data), mimetype=files.image_mime(data), max_age=3600)


def move_team(db, event, form, email, role, back):
    """Shared by judges and organizers: move one team to a place, or go back to Arbiter's order."""
    if event["status"] in ("results", "closed"):
        abort(403, "Results are out; the order can no longer change.")
    if form.get("do") == "reset":
        ranking.reset(db, event, email, role)
        flash("Back to Arbiter's order. Earlier moves stay in the history.")
        return redirect(back + "#ranking")
    if form.get("do") == "by_judges":
        from .org_event import judges_view
        averages = {tid: v["average"] for tid, v in judges_view(db, event).items()}
        if not averages:
            flash("No judge has scored a team yet.")
            return redirect(back + "#ranking")
        ranking.order_by_judges(db, event, averages, email, role)
        flash(f"The order now follows the judges' scores ({len(averages)} teams scored). You can still move any team.")
        return redirect(back + "#ranking")
    team = db.one("SELECT * FROM teams WHERE id = ? AND event_id = ?", (form.get("team_id", ""), event["id"]))
    try:
        to = int(form.get("to", ""))
    except ValueError:
        to = 0
    if not team or to < 1:
        flash("Choose a team and a place (1 or more).")
        return redirect(back + "#ranking")
    frm, to = ranking.move(db, event, team["id"], to, email, role)
    flash(f"{team['project_name'] or team['name']} moved from #{frm} to #{to}. Your order now decides.")
    return redirect(back + f"#team-{team['slug']}")
