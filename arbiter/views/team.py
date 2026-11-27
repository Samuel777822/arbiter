"""Students: the event page, joining or creating a team, the project page, and submissions per round."""
from __future__ import annotations

import io

from flask import abort, flash, g, redirect, render_template, request, send_file, session

from .. import auth, files, teams as tm
from ..auth import login_required


def register(app):
    def event_or_404(slug):
        event = tm.event_by_slug(g.db, slug)
        if not event:
            abort(404)
        return event

    @app.get("/e/<slug>")
    def event_public(slug):
        auth.load_user()
        event = event_or_404(slug)
        team = tm.my_team(g.db, event["id"], g.user["id"]) if g.user else None
        return render_template("team/event.html", event=event, team=team)

    def has_code(event):
        """Did this person enter the hackathon's code (or send it with the form)? Knowing the address is not enough."""
        typed = request.form.get("event_code", "").strip().upper()
        return event["slug"] in session.get("event_ok", []) or (typed and typed == (event["join_code"] or "").upper())

    @app.get("/e/<slug>/join")
    @login_required
    def team_join_page(slug):
        event = event_or_404(slug)
        if tm.my_team(g.db, event["id"], g.user["id"]):
            return redirect(f"/e/{slug}/team")
        return render_template("team/join.html", event=event, code=request.args.get("team", ""), has_code=has_code(event))

    @app.post("/e/<slug>/join")
    @login_required
    def team_join(slug):
        event = event_or_404(slug)
        try:
            if request.form.get("do") == "create":
                if not has_code(event):
                    raise ValueError("Enter your hackathon's code first. Your organizers give it to you.")
                tm.create_team(g.db, event, g.user, name=request.form.get("name", ""), github_username=request.form.get("github", ""))
            else:
                tm.join_team(g.db, event, g.user, request.form.get("code", ""), request.form.get("github", ""))
        except ValueError as exc:
            flash(str(exc))
            return redirect(f"/e/{slug}/join")
        return redirect(f"/e/{slug}/team")

    def my(slug):
        event = event_or_404(slug)
        team = tm.my_team(g.db, event["id"], g.user["id"])
        if not team:
            return event, None
        return event, team

    @app.get("/e/<slug>/team")
    @login_required
    def team_home(slug):
        event, team = my(slug)
        if not team:
            return redirect(f"/e/{slug}/join")
        phases = g.db.all("SELECT * FROM phases WHERE event_id = ? ORDER BY position", (event["id"],))
        subs = {s["phase_id"]: s for s in g.db.all("SELECT * FROM submissions WHERE team_id = ?", (team["id"],))}
        rounds = [{**p, "state": tm.round_state(event, p), "sub": subs.get(p["id"])} for p in phases]
        return render_template("team/home.html", event=event, team=team, members=tm.members(g.db, team["id"]), rounds=rounds,
                               tracks=g.db.all("SELECT * FROM tracks WHERE event_id = ? ORDER BY position", (event["id"],)),
                               problems=g.db.all("SELECT * FROM problem_statements WHERE event_id = ? ORDER BY position", (event["id"],)),
                               news=g.db.all("SELECT * FROM announcements WHERE event_id = ? ORDER BY created_at DESC LIMIT 5", (event["id"],)),
                               me_member=g.db.one("SELECT * FROM team_members WHERE team_id = ? AND user_id = ?", (team["id"], g.user["id"])))

    @app.post("/e/<slug>/team")
    @login_required
    def team_save(slug):
        event, team = my(slug)
        if not team:
            abort(404)
        if event["status"] not in tm.OPEN_STATUSES:
            abort(403, "This hackathon is closed; the project page can no longer change.")
        for problem in tm.save_profile(g.db, event, team, request.form, g.user["id"]):
            flash(problem)
        return redirect(f"/e/{slug}/team")

    @app.get("/e/<slug>/team/round/<phase_id>")
    @login_required
    def team_round(slug, phase_id):
        event, team = my(slug)
        if not team:
            abort(404)
        phase = g.db.one("SELECT * FROM phases WHERE id = ? AND event_id = ?", (phase_id, event["id"]))
        if not phase:
            abort(404)
        sub = tm.submission(g.db, team, phase)
        fields = g.db.all("SELECT * FROM form_fields WHERE event_id = ? AND phase_id = ? ORDER BY position", (event["id"], phase_id))
        files = g.db.all("SELECT * FROM attachments WHERE submission_id = ? ORDER BY created_at", (sub["id"],))
        return render_template("team/round.html", event=event, team=team, phase=phase, sub=sub, fields=fields,
                               answers=tm.answers(g.db, sub["id"]), files=files, state=tm.round_state(event, phase))

    @app.post("/e/<slug>/team/round/<phase_id>")
    @login_required
    def team_round_save(slug, phase_id):
        event, team = my(slug)
        if not team:
            abort(404)
        phase = g.db.one("SELECT * FROM phases WHERE id = ? AND event_id = ?", (phase_id, event["id"]))
        if not phase:
            abort(404)
        if request.form.get("do") == "upload":
            field = g.db.one("SELECT * FROM form_fields WHERE id = ? AND phase_id = ? AND type = 'file'", (request.form.get("field_id", ""), phase_id))
            upload = request.files.get("file")
            if field and upload:
                problem = tm.save_upload(g.db, event, team, phase, field, upload)
                flash(problem or f"Uploaded {upload.filename}.")
            return redirect(f"/e/{slug}/team/round/{phase_id}")
        try:
            problems = tm.save_answers(g.db, event, team, phase, request.form, submit=request.form.get("do") == "submit")
        except ValueError as exc:
            abort(403, str(exc))
        for p in problems:
            flash(p)
        if request.form.get("do") == "submit" and not problems:
            flash("Submitted. You can still change it until the deadline.")
            return redirect(f"/e/{slug}/team")
        if not problems:
            flash("Saved as a draft.")
        return redirect(f"/e/{slug}/team/round/{phase_id}")

    @app.get("/files/<att_id>")
    @login_required
    def attachment(att_id):
        """Only the team itself, its organizers and its judges may open a team's file."""
        att = g.db.one("SELECT a.*, t.event_id, e.org_id FROM attachments a JOIN teams t ON t.id = a.team_id "
                       "JOIN events e ON e.id = t.event_id WHERE a.id = ?", (att_id,))
        if not att:
            abort(404)
        uid = g.user["id"]
        allowed = (g.db.one("SELECT 1 AS x FROM team_members WHERE team_id = ? AND user_id = ?", (att["team_id"], uid))
                   or g.db.one("SELECT 1 AS x FROM org_members WHERE org_id = ? AND user_id = ?", (att["org_id"], uid))
                   or g.db.one("SELECT 1 AS x FROM event_judges WHERE event_id = ? AND user_id = ?", (att["event_id"], uid)))
        if not allowed:
            abort(404)
        data = files.get(g.db, att["storage_key"])
        if data is None:
            abort(404)
        return send_file(io.BytesIO(data), mimetype=att["mime"], download_name=att["filename"],
                         as_attachment=not att["mime"].startswith("image/"))
