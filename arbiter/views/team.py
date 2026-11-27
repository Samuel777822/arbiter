"""Students: the event page, joining or creating a team, the project page, and submissions per round."""
from __future__ import annotations

import io

from flask import abort, flash, g, redirect, render_template, request, send_file, session

from .. import auth, events as ev, files, mail, payments, teams as tm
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
        return render_template("team/event.html", event=event, team=team, setup=ev.load(g.db, event), policies=ev.POLICIES)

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
        draft, errors = session.pop("profile_draft", {}), session.pop("profile_errors", {})
        last_payment = g.db.one("SELECT * FROM payments WHERE team_id = ? ORDER BY created_at DESC LIMIT 1", (team["id"],))
        return render_template("team/home.html", event=event, team=team, members=tm.members(g.db, team["id"]), rounds=rounds,
                               draft=draft, errors=errors, pay_online=payments.enabled(), last_payment=last_payment,
                               payment_result=request.args.get("payment", ""), join_link=f"{mail.base_url()}/e/{slug}/join?team={team['invite_code']}",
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
        problems = tm.save_profile(g.db, event, team, request.form, g.user["id"])
        if problems:
            # keep what they typed, and say which box is wrong, right next to it (27 Nov)
            session["profile_draft"] = {k: request.form.get(k, "")[:500] for k in ("repo_url", "live_url", "github_username")}
            session["profile_errors"] = {("repo_url" if p.startswith("The repository") else "live_url" if p.startswith("The live link")
                                          else "github_username"): p for p in problems}
            flash("Saved, except for the box marked below.")
            return redirect(f"/e/{slug}/team#project")
        flash("Saved.")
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
        team = g.db.one("SELECT * FROM teams WHERE id = ?", (team["id"],))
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
        first_time = tm.submission(g.db, team, phase)["status"] != "submitted"
        try:
            problems = tm.save_answers(g.db, event, team, phase, request.form, submit=request.form.get("do") == "submit")
        except ValueError as exc:
            abort(403, str(exc))
        for p in problems:
            flash(p)
        if request.form.get("do") == "submit" and not problems:
            flash("Submitted. You can still change it until the deadline." + (" We've emailed you a copy." if first_time else ""))
            if first_time:
                receipt(event, team, phase)
            return redirect(f"/e/{slug}/team")
        if not problems:
            flash("Saved as a draft.")
        return redirect(f"/e/{slug}/team/round/{phase_id}")

    def receipt(event, team, phase):
        """The person who submitted gets a short confirmation, once per round, with what Arbiter will look at (27 Nov). One
        email, not one per member: the free email plan sends 300 a day."""
        fresh = g.db.one("SELECT * FROM teams WHERE id = ?", (team["id"],))
        lines = [f"{team['name']}'s submission for \"{phase['name']}\" in {event['name']} is in.", "",
                 f"Project: {fresh.get('project_name') or team['name']}",
                 f"GitHub: {fresh.get('repo_url') or 'not added yet'}",
                 f"Live link: {fresh.get('live_url') or 'none'}", "",
                 f"You can still change it until the deadline: {mail.base_url()}/e/{event['slug']}/team/round/{phase['id']}",
                 "Arbiter reads your code as it is at the deadline.", "", "— Arbiter"]
        mail.send(g.db, g.user["email"], f"Submitted: {team['name']} · {event['name']}", "\n".join(lines), kind="submitted",
                  org_id=event["org_id"], event_id=event["id"])

    # ---------------------------------------------------------------- paying the team's fee online (Paytm)
    @app.post("/e/<slug>/team/pay")
    @login_required
    def team_pay(slug):
        event, team = my(slug)
        if not team:
            abort(404)
        try:
            pay = payments.start(g.db, event, team, g.user, f"{mail.base_url()}/payments/paytm/callback")
        except ValueError as exc:
            flash(str(exc))
            return redirect(f"/e/{slug}/team")
        g.db.commit()
        host = payments.settings()["host"]
        resp = app.make_response(render_template("team/pay.html", event=event, team=team, pay=pay, script=payments.script_url(),
                                                 amount=payments.amount_text(pay["amount_paise"])))
        # only this page may load Paytm's checkout (its script, its window and its calls)
        resp.headers["Content-Security-Policy"] = (
            f"default-src 'self'; script-src 'self' 'unsafe-inline' {host}; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com {host}; "
            f"font-src 'self' https://fonts.gstatic.com {host}; img-src 'self' data: https:; connect-src 'self' {host}; "
            f"frame-src {host}; form-action 'self' {host}; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
        return resp

    @app.post("/payments/paytm/callback")
    def paytm_callback():
        """Paytm posts the result here. The signature is checked, then Paytm is asked directly; only that answer counts."""
        form = {k: request.form.get(k, "") for k in request.form}
        order_id = form.get("ORDERID", "")
        pay = g.db.one("SELECT p.*, e.slug FROM payments p JOIN events e ON e.id = p.event_id WHERE p.order_id = ?", (order_id,))
        if not pay:
            abort(404)
        genuine = payments.callback_is_genuine(form)
        g.db.audit("payment_callback", "paytm", event_id=pay["event_id"], order=order_id, genuine=genuine, status=form.get("STATUS", ""))
        try:
            result = payments.confirm(g.db, order_id)
        except Exception:
            result = {"status": "pending"}
        # the browser comes back from Paytm's site, so the sign-in cookie may not be sent with this post: say it in the address
        return redirect(f"/e/{pay['slug']}/team?payment={result['status']}")

    @app.post("/e/<slug>/team/pay/check")
    @login_required
    def team_pay_check(slug):
        """For a payment still marked 'pending': ask Paytm again."""
        event, team = my(slug)
        if not team:
            abort(404)
        pay = g.db.one("SELECT * FROM payments WHERE team_id = ? ORDER BY created_at DESC LIMIT 1", (team["id"],))
        if pay:
            try:
                pay = payments.confirm(g.db, pay["order_id"])
            except Exception:
                pass
        return redirect(f"/e/{slug}/team?payment={pay['status'] if pay else 'none'}")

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
