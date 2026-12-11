"""Students: the event page, joining or creating a team, the project page, and submissions per round."""
from __future__ import annotations

import io
import re

from flask import abort, flash, g, make_response, redirect, render_template, request, send_file, session

from .. import auth, cards, certdesign, events as ev, files, linkcheck, mail, payments, student, teams as tm
from ..auth import login_required


CODE_RE = re.compile(r"ARB-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}")   # 1 Dec: the only certificate code format (60 bits)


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
            if not has_code(event):                         # 28 Nov: both creating and joining need the hackathon's code
                raise ValueError("Enter your hackathon's code first. Your organizers give it to you.")
            if request.form.get("do") == "create":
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
        members, rnds = tm.members(g.db, team["id"]), student.rounds(g.db, event, team)
        last_payment = g.db.one("SELECT * FROM payments WHERE team_id = ? ORDER BY created_at DESC LIMIT 1", (team["id"],))
        return render_template("team/home.html", event=event, team=team, members=members, rounds=rnds, tab="overview",
                               j=student.journey(event, team, members, rnds, linkcheck.last(g.db, team)),
                               pay_online=payments.enabled(), last_payment=last_payment, payment_result=request.args.get("payment", ""),
                               news=g.db.all("SELECT * FROM announcements WHERE event_id = ? ORDER BY created_at DESC LIMIT 5", (event["id"],)))

    def team_or_join(slug):
        event, team = my(slug)
        if not team:
            abort(404)
        return event, team

    @app.get("/e/<slug>/team/project")
    @login_required
    def team_project(slug):
        event, team = team_or_join(slug)
        draft, errors = session.pop("profile_draft", {}), session.pop("profile_errors", {})
        return render_template("team/project.html", event=event, team=team, tab="project", draft=draft, errors=errors,
                               check=linkcheck.last(g.db, team),
                               tracks=g.db.all("SELECT * FROM tracks WHERE event_id = ? ORDER BY position", (event["id"],)),
                               problems=g.db.all("SELECT * FROM problem_statements WHERE event_id = ? ORDER BY position", (event["id"],)),
                               me_member=g.db.one("SELECT * FROM team_members WHERE team_id = ? AND user_id = ?", (team["id"], g.user["id"])))

    @app.post("/e/<slug>/team/check")
    @login_required
    def team_check(slug):
        event, team = team_or_join(slug)
        g.db.run("DELETE FROM facts WHERE team_id = ? AND kind = 'linkcheck'", (team["id"],))   # shows "Checking..." until done
        linkcheck.check_soon(g.db, team["id"])
        return redirect(f"/e/{slug}/team/project#links")

    @app.get("/e/<slug>/team/members")
    @login_required
    def team_members(slug):
        event, team = team_or_join(slug)
        return render_template("team/members.html", event=event, team=team, tab="members", members=tm.members(g.db, team["id"]),
                               join_link=f"{mail.base_url()}/e/{slug}/join?team={team['invite_code']}")

    def project_url(event, team):
        return f"{mail.base_url()}/p/{event['slug']}/{team['slug']}"

    @app.get("/e/<slug>/team/share")
    @login_required
    def team_share(slug):
        event, team = team_or_join(slug)
        return render_template("team/share.html", event=event, team=team, tab="share", url=project_url(event, team),
                               awards=student.awards(g.db, event, team))

    @app.post("/e/<slug>/team/public")
    @login_required
    def team_public(slug):
        event, team = team_or_join(slug)
        public = 1 if request.form.get("public") == "1" else 0
        g.db.update("teams", {"id": team["id"]}, {"gallery_visible": public})
        flash("Your project page is public: anyone with the link or the QR code can open it." if public
              else "Your project page is private again. Only your team can open it.")
        return redirect(f"/e/{slug}/team/share")

    @app.get("/e/<slug>/team/card.png")
    @login_required
    def team_card(slug):
        event, team = team_or_join(slug)
        names = [m["name"] or m["email"].split("@")[0] for m in tm.members(g.db, team["id"])]
        award = (student.awards(g.db, event, team) or [""])[0] if event["status"] in student.AFTER else ""
        data = cards.share_card(event_name=event["name"], project=team.get("project_name") or "", tagline=team.get("tagline") or "",
                                team=team["name"], members=names, url=project_url(event, team), award=award)
        return send_file(io.BytesIO(data), mimetype="image/png", as_attachment=request.args.get("download") == "1",
                         download_name=f"{team['slug']}-arbiter-card.png", max_age=0)

    @app.get("/e/<slug>/team/results")
    @login_required
    def team_results(slug):
        event, team = team_or_join(slug)
        conf = student.settings(event)
        after = event["status"] in student.AFTER
        return render_template("team/results.html", event=event, team=team, tab="results", after=after,
                               awards=student.awards(g.db, event, team) if after else [],
                               feedback=student.feedback(g.db, team) if after and (conf.get("feedback") or {}).get("enabled") else None,
                               certificates=student.certs_out(event), own_certs=student.own_certificates(event),
                               cert_code=student.certificate_for(g.db, event, team, g.user)["code"] if student.certs_out(event) else "",
                               feedback_on=(conf.get("feedback") or {}).get("enabled", False), certs_on=(conf.get("cert") or {}).get("enabled", False))

    @app.get("/e/<slug>/team/certificate.<kind>")
    @login_required
    def team_certificate(slug, kind):
        event, team = team_or_join(slug)
        if kind not in ("png", "pdf") or not student.certs_out(event):
            abort(404)
        return certificate_file(event, team, g.user, kind)

    @app.get("/e/<slug>/team/complimentary.<kind>")
    @login_required
    def team_complimentary(slug, kind):
        """Arbiter's own congratulations, for every participant after the results. Never the official certificate."""
        event, team = team_or_join(slug)
        if kind not in ("png", "pdf") or event["status"] not in student.AFTER:
            abort(404)
        return certificate_file(event, team, g.user, kind, complimentary=True)

    def certificate_file(event, team, user, kind, complimentary=False):
        row = student.certificate_for(g.db, event, team, user, "complimentary" if complimentary else "official")
        # 11 Dec (audit): a conditional GET. The tag is made from everything printed on the certificate, BEFORE drawing it, so
        # opening it again answers "304 Not Modified" without drawing (the drawing is the costly part); any change, a new award
        # or a new design, makes a new tag and a fresh drawing.
        import hashlib
        design = "complimentary-1" if complimentary else certdesign.version((student.settings(event).get("cert") or {}))
        tag = hashlib.sha256("|".join(str(x) for x in (row["code"], row["name"], row["award"], team["name"], team.get("project_name"),
                                                         event["name"], event.get("ends_at"), design, kind)).encode()).hexdigest()[:32]
        if tag in request.if_none_match:
            resp = make_response("", 304)
            resp.set_etag(tag)
            resp.headers["Cache-Control"] = "private, max-age=3600"
            return resp
        im = student.draw_certificate(g.db, event, team, row, complimentary=complimentary)
        data = cards.pdf(im) if kind == "pdf" else cards.png(im)
        resp = send_file(io.BytesIO(data), mimetype="application/pdf" if kind == "pdf" else "image/png", as_attachment=True,
                         download_name=f"{'complimentary-' if complimentary else ''}certificate-{row['code']}.{kind}", etag=tag)
        resp.headers["Cache-Control"] = "private, max-age=3600"        # this person's browser keeps it an hour; never a shared cache
        return resp

    @app.get("/verify")
    def certificate_verify():
        """1 Dec (boss): anyone can check a certificate: type its code, or take or upload a photo of its QR code."""
        auth.load_user()
        code = re.sub(r"[^A-Z0-9-]", "", (request.args.get("code") or "").strip().upper())[:20]
        if code:
            return redirect(f"/c/{code}")
        return render_template("public/verify.html", host=mail.base_url().split("//")[-1].rstrip("/"))   # never the Render address

    @app.get("/c/<code>")
    def certificate_check(code):
        """Anyone can check a certificate: its code shows who it was given to, for which hackathon, and when."""
        auth.load_user()
        from .. import limits
        if limits.too_many("certificate_check"):                   # friction per person; the codes themselves are unguessable
            abort(429)
        code = (code or "").strip().upper()
        if not CODE_RE.fullmatch(code):                             # only 60-bit codes exist: anything else is not ours
            return render_template("public/certificate.html", c=None, code=code), 404
        row = g.db.one("SELECT c.*, e.name AS event_name, e.slug, e.ends_at, o.name AS org_name, t.name AS team_name, t.project_name "
                       "FROM certificates c JOIN events e ON e.id = c.event_id JOIN organizations o ON o.id = e.org_id "
                       "JOIN teams t ON t.id = c.team_id WHERE c.code = ?", ((code or "").strip().upper()[:20],))
        return render_template("public/certificate.html", c=row, code=code), (200 if row else 404)

    @app.post("/e/<slug>/team")
    @login_required
    def team_save(slug):
        event, team = my(slug)
        if not team:
            abort(404)
        if event["status"] not in tm.OPEN_STATUSES:
            abort(403, "This hackathon is closed; the project page can no longer change.")
        before = dict(team)
        problems = tm.save_profile(g.db, event, team, request.form, g.user["id"])
        fresh = g.db.one("SELECT * FROM teams WHERE id = ?", (team["id"],))
        if (fresh["repo_url"], fresh["live_url"]) != (before["repo_url"], before["live_url"]) or not linkcheck.last(g.db, fresh):
            linkcheck.check_soon(g.db, fresh["id"])               # 28 Nov: tell the team if a link doesn't work (11 Dec: after the save)
        if problems:
            # keep what they typed, and say which box is wrong, right next to it (27 Nov)
            session["profile_draft"] = {k: request.form.get(k, "")[:500] for k in ("repo_url", "live_url", "github_username")}
            session["profile_errors"] = {("repo_url" if p.startswith("The repository") else "live_url" if p.startswith("The live link")
                                          else "github_username"): p for p in problems}
            flash("Saved, except for the box marked below.")
            return redirect(f"/e/{slug}/team/project")
        flash("Saved.")
        return redirect(f"/e/{slug}/team/project")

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
