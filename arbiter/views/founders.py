"""The founders' console: every organization, quotes to price, spending, and the email outbox."""
from __future__ import annotations

import json

from flask import abort, flash, g, redirect, render_template, request

from .. import events as ev, mail, people, quote
from ..auth import founders_only
from ..db import new_id, now


STEP_WORDS = {"facts": "Reading the code", "build": "Testing on a clean computer", "build_poll": "Waiting for the test computer",
              "vision": "Looking at the live site", "review": "Writing a team's report", "rank": "Ranking every team",
              "shortlist": "Ranking every team", "deep": "Deep review of a top team", "finish": "Opening the judging room",
              "write": "Writing the judges' explanation", "watch": "Reading new commits during the event", "freeze": "Freezing work at a deadline"}
MODEL_WORDS = {"anthropic/claude-sonnet-5.5": "Claude Sonnet", "anthropic/claude-haiku-5.5": "Claude Haiku",
               "deepseek/deepseek-v4.1-flash": "DeepSeek", "google/gemini-3.8-flash": "Gemini Flash"}


def register(app):
    @app.get("/founders")
    @founders_only
    def founders():
        orgs = g.db.all("SELECT o.*, (SELECT COUNT(*) FROM events e WHERE e.org_id = o.id) AS events, "
                        "(SELECT COUNT(*) FROM teams t JOIN events e ON e.id = t.event_id WHERE e.org_id = o.id) AS teams "
                        "FROM organizations o ORDER BY CASE o.status WHEN 'pending' THEN 0 ELSE 1 END, o.created_at DESC")
        waiting = g.db.all("SELECT e.*, o.name AS org_name FROM events e JOIN organizations o ON o.id = e.org_id "
                           "WHERE e.status = 'quote_requested' ORDER BY e.updated_at")
        totals = {"orgs": len(orgs), "pending": sum(o["status"] == "pending" for o in orgs) + len(waiting),
                  "events": g.db.value("SELECT COUNT(*) AS n FROM events", default=0),
                  "teams": g.db.value("SELECT COUNT(*) AS n FROM teams", default=0),
                  "spent": g.db.value("SELECT COALESCE(SUM(cost_paise), 0) AS n FROM agent_runs", default=0),
                  "live": g.db.value("SELECT COUNT(*) AS n FROM events WHERE status = 'judging'", default=0)}
        return render_template("founders.html", orgs=orgs, totals=totals, waiting=waiting, needs=needs_now(orgs, waiting))

    def needs_now(orgs, waiting):
        """27 Nov: what a founder must do, as cards with one button each, most urgent first."""
        import os as _os
        out = []
        if not (_os.getenv("BREVO_API_KEY", "").strip() and _os.getenv("EMAIL_FROM", "").strip()):
            out.append({"tone": "urgent", "kind": "Email is not set up", "title": "No emails are being sent",
                        "text": "Organizers, judges and students get no emails (prices, judging rooms, join codes). Add BREVO_API_KEY "
                                "and EMAIL_FROM in Render's Environment settings.", "href": "/founders/outbox", "button": "See the emails waiting"})
        for o in orgs:
            if o["status"] == "pending":
                out.append({"tone": "act", "kind": "New organizer", "title": f"Approve {o['name']}?",
                            "text": f"{o['contact_name'] or o['contact_email']} ({o['kind']}{', ' + o['city'] if o['city'] else ''}) asked to "
                                    "host hackathons on Arbiter.", "form": f"/founders/org/{o['id']}/status", "button": "Approve"})
        for e in waiting:
            out.append({"tone": "act", "kind": "Price needed", "title": f"Price {e['name']}",
                        "text": f"{e['org_name']} finished setting it up (about {e['expected_teams_max'] or '?'} teams) and is waiting "
                                "for the fee per team.", "href": f"/founders/quote/{e['id']}", "button": "Work out the price"})
        failed = g.db.value("SELECT COUNT(*) AS n FROM jobs WHERE status = 'failed' AND finished_at >= ?",
                            (_since_days(2),), default=0)
        if failed:
            out.append({"tone": "warn", "kind": "Engine", "title": f"{failed} step{'s' if failed != 1 else ''} could not be done",
                        "text": "In the last two days. Each team still got a report; see why and try again if the cause is fixed.",
                        "href": "/founders/health", "button": "See what went wrong"})
        for e in g.db.all("SELECT e.id, e.name, e.slug FROM events e WHERE e.status = 'judging'"):
            out.append({"tone": "info", "kind": "Judging now", "title": e["name"], "text": "Arbiter is reading and testing its teams.",
                        "href": f"/progress/{e['slug']}", "button": "Watch the progress"})
        return out

    def _since_days(days):
        from datetime import datetime, timedelta, timezone
        return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")

    @app.post("/founders/org/<org_id>/status")
    @founders_only
    def founders_org_status(org_id):
        status = request.form.get("status", "")
        if status not in ("approved", "suspended"):
            abort(400)
        if not g.db.one("SELECT id FROM organizations WHERE id = ?", (org_id,)):
            abort(404)
        people.set_org_status(g.db, org_id, status, g.user["email"])
        return redirect("/founders")

    @app.get("/founders/quote/<event_id>")
    @founders_only
    def founders_quote(event_id):
        event = g.db.one("SELECT e.*, o.name AS org_name, o.slug AS org_slug, o.contact_name, o.contact_email FROM events e "
                         "JOIN organizations o ON o.id = e.org_id WHERE e.id = ?", (event_id,))
        if not event:
            abort(404)
        setup = ev.load(g.db, event)
        plan = quote.team_plan(setup)
        last = g.db.one("SELECT * FROM quotes WHERE event_id = ? ORDER BY created_at DESC", (event_id,))
        message = quote.organizer_message(event, {"contact_name": event["contact_name"]}, plan,
                                          f"{mail.base_url()}/org/{event['org_slug']}/e/{event['slug']}/setup/review",
                                          signer=g.user.get("name") or "")
        return render_template("founders/quote.html", event=event, setup=setup, plan=plan, last=last, message=message,
                               types=ev.TYPES, wants=ev.WANTS, costs=quote.COSTS)

    @app.post("/founders/quote/<event_id>")
    @founders_only
    def founders_send_quote(event_id):
        event = g.db.one("SELECT e.*, o.name AS org_name, o.slug AS org_slug, o.contact_email, o.contact_name FROM events e "
                         "JOIN organizations o ON o.id = e.org_id WHERE e.id = ?", (event_id,))
        if not event:
            abort(404)
        setup = ev.load(g.db, event)
        est = quote.estimate(setup)
        try:
            per_team = int(request.form.get("per_team", est["per_team"]))
            min_fee = int(request.form.get("min_fee", 0))              # 27 Nov: teams pay; no minimum charged to the organizer
            deep = int(request.form.get("deep", est["shortlist"]))
        except ValueError:
            abort(400, "Prices must be whole rupees.")
        if per_team < 1 or min_fee < 0 or deep < 1:
            abort(400, "The price must be at least ₹1 a team and there must be at least one deep review.")
        plan = quote.team_plan(setup, price=per_team, deep=deep)
        g.db.run("UPDATE quotes SET status = 'superseded' WHERE event_id = ? AND status IN ('draft', 'sent')", (event_id,))
        g.db.insert("quotes", {"id": new_id(), "event_id": event_id, "typical_paise": est["typical"] * 100,
                               "worst_paise": est["worst"] * 100, "suggested_per_team_paise": est["per_team"] * 100,
                               "final_per_team_paise": per_team * 100, "min_fee_paise": min_fee * 100, "shortlist_size": deep,
                               "detail": json.dumps({"est": est, "plan": plan, "message": request.form.get("message", "")[:6000]}),
                               "status": "sent", "created_at": now(), "decided_by": g.user["email"]})
        settings = json.loads(event.get("settings") or "{}")
        settings["deep_short"] = request.form.get("deep_short") == "1"            # the shorter deep review only when ticked
        g.db.update("events", {"id": event_id}, {"status": "quoted", "price_per_team_paise": per_team * 100,
                                                 "min_fee_paise": min_fee * 100, "max_deep_reviews": deep,
                                                 "settings": json.dumps(settings), "updated_at": now()})
        body = request.form.get("message", "").strip()[:6000] or quote.organizer_message(
            event, {"contact_name": event.get("contact_name", "")}, plan,
            f"{mail.base_url()}/org/{event['org_slug']}/e/{event['slug']}/setup/review", signer=g.user.get("name") or "")
        mail.send(g.db, event["contact_email"], f"Your price for {event['name']}: ₹{per_team} per team, paid by each team",
                  body, kind="quote_sent", org_id=event["org_id"], event_id=event_id)
        g.db.audit("quote_sent", g.user["email"], org_id=event["org_id"], event_id=event_id, per_team=per_team, min_fee=min_fee, deep=deep)
        flash(f"Quote sent to {event['org_name']}.")
        return redirect("/founders")

    @app.get("/founders/outbox")
    @founders_only
    def founders_outbox():
        q = request.args.get("q", "").strip()[:80]
        if q:
            like = f"%{q.lower()}%"
            mails = g.db.all("SELECT * FROM outbox WHERE lower(to_email) LIKE ? OR lower(subject) LIKE ? OR lower(body) LIKE ? "
                             "ORDER BY created_at DESC LIMIT 200", (like, like, like))
        else:
            mails = g.db.all("SELECT * FROM outbox ORDER BY created_at DESC LIMIT 200")
        counts = {r["status"]: r["n"] for r in g.db.all("SELECT status, COUNT(*) AS n FROM outbox GROUP BY status")}
        import os as _os
        ready = bool(_os.getenv("BREVO_API_KEY", "").strip() and _os.getenv("EMAIL_FROM", "").strip())
        return render_template("founders/outbox.html", mails=mails, email_ready=ready, q=q, counts=counts,
                               sender=_os.getenv("EMAIL_FROM", "").strip())

    @app.get("/founders/outbox/track")
    @founders_only
    def founders_mail_track():
        """What really happened to the emails sent to one address, straight from Brevo."""
        from .. import mail
        email = request.args.get("email", "").strip().lower()[:200]
        result = mail.brevo_events(email) if email else {}
        return render_template("founders/track.html", email=email, result=result)

    @app.post("/founders/outbox/write")
    @founders_only
    def founders_mail_write():
        """A founder writes one email (to a teammate, an organizer...). It goes through Brevo and stays in this log."""
        import re as _re
        from .. import mail
        to = request.form.get("to", "").strip().lower()[:200]
        subject = request.form.get("subject", "").strip()[:200]
        body = request.form.get("body", "").strip()[:20000]
        if not _re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", to) or not subject or len(body) < 2:
            flash("Write an address, a subject and a message.")
            return redirect("/founders/outbox#write")
        row = mail.send(g.db, to, subject, body, kind="founder_note")
        g.db.audit("mail_written", g.user["email"], to=to, subject=subject[:120])
        ok = g.db.one("SELECT status, error FROM outbox WHERE id = ?", (row["id"],))
        flash(f"Sent to {to}." if ok["status"] == "sent" else f"Not delivered: {ok['error'] or 'email is not set up'}.")
        return redirect("/founders/outbox")

    @app.post("/founders/outbox/test")
    @founders_only
    def founders_mail_test():
        """A short test email to the founder who presses it: proves Brevo delivers, without bothering anyone else."""
        from .. import mail
        row = mail.send(g.db, g.user["email"], "Arbiter test email",
                        "This is a test from Arbiter's founders' console.\n\nIf you can read this in your inbox, email works.\n\n— Arbiter",
                        kind="test")
        status = g.db.one("SELECT status, error FROM outbox WHERE id = ?", (row["id"],))
        flash(f"Test email sent to {g.user['email']}. Check your inbox (and spam)." if status["status"] == "sent" else
              f"The test email was not delivered: {status['error'] or 'email is not set up'}.")
        return redirect("/founders/outbox")

    @app.post("/founders/outbox/<mail_id>/<do>")
    @founders_only
    def founders_mail_again(mail_id, do):
        """'copy': send this email to me, marked as a test, to see exactly what its reader got. 'resend': send it again to
        its reader (for emails written before email was set up, or that failed)."""
        from .. import mail
        m = g.db.one("SELECT * FROM outbox WHERE id = ?", (mail_id,))
        if not m or do not in ("copy", "resend"):
            abort(404)
        to = g.user["email"] if do == "copy" else m["to_email"]
        subject = f"[Test copy] {m['subject']}" if do == "copy" else m["subject"]
        body = (f"(A test copy. The original went to {m['to_email']}.)\n\n" if do == "copy" else "") + m["body"]
        row = mail.send(g.db, to, subject, body, kind=m["kind"] if do == "resend" else "test", org_id=m["org_id"], event_id=m["event_id"])
        if do == "resend" and m["status"] in ("local", "failed"):
            g.db.update("outbox", {"id": m["id"]}, {"error": "sent again"})
        g.db.audit("mail_" + do, g.user["email"], to=to, subject=m["subject"][:120])
        ok = g.db.one("SELECT status, error FROM outbox WHERE id = ?", (row["id"],))
        flash((f"Sent to {to}." if ok["status"] == "sent" else f"Not delivered: {ok['error'] or 'email is not set up'}."))
        return redirect("/founders/outbox" + (f"?q={request.args.get('q')}" if request.args.get("q") else ""))

    @app.get("/founders/events")
    @founders_only
    def founders_events():
        rows = g.db.all("SELECT e.*, o.name AS org_name, (SELECT COUNT(*) FROM teams t WHERE t.event_id = e.id) AS teams, "
                        "(SELECT COUNT(*) FROM jobs j WHERE j.event_id = e.id AND j.status IN ('queued', 'running')) AS waiting, "
                        "(SELECT COUNT(*) FROM jobs j WHERE j.event_id = e.id AND j.status = 'failed') AS failed "
                        "FROM events e JOIN organizations o ON o.id = e.org_id ORDER BY e.created_at DESC")
        by_model = g.db.all("SELECT model, step, COUNT(*) AS calls, SUM(cost_paise) AS paise FROM agent_runs WHERE status = 'ok' "
                            "GROUP BY model, step ORDER BY paise DESC")
        from ..auth import dev_login_allowed
        return render_template("founders/events.html", rows=rows, by_model=by_model, test_controls=dev_login_allowed(),
                               step_words=STEP_WORDS, model_words=MODEL_WORDS)

    @app.get("/founders/events/<event_id>/report")
    @founders_only
    def founders_run_report(event_id):
        """Every AI call for one hackathon: for which team, why, how long, what it cost, next to what the organizer pays."""
        from .. import run_report
        event = g.db.one("SELECT e.*, o.name AS org_name FROM events e JOIN organizations o ON o.id = e.org_id WHERE e.id = ?", (event_id,))
        if not event:
            abort(404)
        return render_template("founders/report.html", event=event, r=run_report.build(g.db, event))

    @app.get("/founders/events/<event_id>/report.csv")
    @founders_only
    def founders_run_report_csv(event_id):
        import csv
        import io
        from flask import Response
        from .. import run_report
        event = g.db.one("SELECT * FROM events WHERE id = ?", (event_id,))
        if not event:
            abort(404)
        buf = io.StringIO()
        csv.writer(buf).writerows(run_report.csv_rows(run_report.build(g.db, event)))
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=arbiter-ai-calls-{event['slug']}.csv"})

    @app.get("/founders/teams/<team_id>/story")
    @founders_only
    def founders_story(team_id):
        """Try the writer on one team with DeepSeek, Haiku or Gemini, and read each version (27 Nov)."""
        from .. import reports, writer
        team = g.db.one("SELECT * FROM teams WHERE id = ?", (team_id,))
        if not team:
            abort(404)
        event = g.db.one("SELECT * FROM events WHERE id = ?", (team["event_id"],))
        key = request.args.get("model", "haiku")
        key = key if key in writer.MODELS else "haiku"
        versions = {k: writer.story_of(g.db, team_id, k) for k in writer.MODELS}
        waiting = g.db.one("SELECT 1 AS x FROM jobs WHERE team_id = ? AND kind = 'write' AND status IN ('queued', 'running') "
                           "AND payload LIKE ?", (team_id, f'%"{key}"%'))
        view = reports.team_view(g.db, event, team)
        return render_template("founders/story.html", team=team, event=event, key=key, models=writer.MODELS, versions=versions,
                               s=versions.get(key) or {}, waiting=bool(waiting), v=view)

    @app.post("/founders/teams/<team_id>/story")
    @founders_only
    def founders_story_write(team_id):
        from .. import engine, writer
        from ..db import new_id
        team = g.db.one("SELECT * FROM teams WHERE id = ?", (team_id,))
        key = request.form.get("model", "")
        if not team or key not in writer.MODELS:
            abort(404)
        engine.enqueue(g.db, "write", team["event_id"], team_id, {"model": key}, dedupe=f"write-try:{team_id}:{key}:{new_id()}")
        g.db.audit("writer_tried", g.user["email"], event_id=team["event_id"], team=team["name"], model=key)
        return redirect(f"/founders/teams/{team_id}/story?model={key}")

    @app.post("/founders/teams/<team_id>/story/use")
    @founders_only
    def founders_story_use(team_id):
        """The founder liked a trial version better: judges read that one from now on."""
        from .. import engine, writer
        team = g.db.one("SELECT * FROM teams WHERE id = ?", (team_id,))
        key = request.form.get("model", "")
        story = writer.story_of(g.db, team_id, key) if team and key in writer.MODELS else {}
        if not story:
            abort(404)
        engine.put_facts(g.db, team_id, "story", story)
        g.db.audit("writer_chosen", g.user["email"], event_id=team["event_id"], team=team["name"], model=key)
        flash(f"Judges now read the {key} version for {team['name']}.")
        return redirect(f"/founders/teams/{team_id}/story?model={key}")

    @app.post("/founders/events/<event_id>/write-all")
    @founders_only
    def founders_write_all(event_id):
        """Write (or write again) the explanation judges read, for every team, with the default writer (27 Nov)."""
        from .. import engine
        from ..db import new_id
        event = g.db.one("SELECT * FROM events WHERE id = ?", (event_id,))
        if not event:
            abort(404)
        teams = g.db.all("SELECT t.id FROM teams t WHERE t.event_id = ? AND t.status = 'active' "
                         "AND EXISTS (SELECT 1 FROM reports r WHERE r.team_id = t.id)", (event_id,))
        busy = {r["team_id"] for r in g.db.all("SELECT team_id FROM jobs WHERE event_id = ? AND kind = 'write' "
                                                "AND status IN ('queued', 'running')", (event_id,))}
        teams = [t for t in teams if t["id"] not in busy]          # pressed twice: the teams already being written are skipped
        batch = new_id()
        for t in teams:
            engine.enqueue(g.db, "write", event_id, t["id"], {}, dedupe=f"write-all:{t['id']}:{batch}")
        g.db.audit("writer_all", g.user["email"], event_id=event_id, teams=len(teams))
        if teams:
            flash(f"Writing the judges' explanation for {len(teams)} team{'s' if len(teams) != 1 else ''}, "
                  "10 at a time. Each takes about a minute.")
        else:
            flash("Those explanations are already being written. Nothing new was started.")
        return redirect("/founders/events")

    @app.post("/founders/events/<event_id>/end-now")
    @founders_only
    def founders_end_now(event_id):
        """Laptop only, for testing: the hackathon's deadline becomes this minute and judging starts at once."""
        from .. import clock, engine
        from ..auth import dev_login_allowed
        if not dev_login_allowed():
            abort(404)
        e = g.db.one("SELECT * FROM events WHERE id = ?", (event_id,))
        if not e or e["status"] not in ("ready", "live"):
            flash("Only a hackathon that is open or running can be ended.")
            return redirect("/founders/events")
        stamp = clock.local_now(e["timezone"] or "Asia/Kolkata")
        for p in g.db.all("SELECT * FROM phases WHERE event_id = ?", (e["id"],)):
            if not p["deadline"] or p["deadline"] > stamp:
                g.db.update("phases", {"id": p["id"]}, {"deadline": stamp})
        changes = {"ends_at": stamp, "status": "live", "updated_at": now()}
        if not e["starts_at"] or e["starts_at"] > stamp:
            changes["starts_at"] = stamp
        g.db.update("events", {"id": e["id"]}, changes)
        g.db.audit("test_ended_now", g.user["email"], org_id=e["org_id"], event_id=e["id"], at=stamp)
        engine.start_judging(g.db, {**e, **changes})
        flash(f"{e['name']} ended at {stamp.replace('T', ' ')} (test). Arbiter is reading and testing every team now.")
        return redirect("/founders/events")

    @app.get("/founders/health")
    @founders_only
    def founders_health():
        from .. import clock
        stamp = clock.utcnow().isoformat(timespec="seconds")
        failed = g.db.all("SELECT j.*, e.name AS event_name, t.name AS team_name FROM jobs j LEFT JOIN events e ON e.id = j.event_id "
                          "LEFT JOIN teams t ON t.id = j.team_id WHERE j.status = 'failed' ORDER BY j.created_at DESC LIMIT 100")
        stuck = g.db.all("SELECT j.*, e.name AS event_name FROM jobs j LEFT JOIN events e ON e.id = j.event_id "
                         "WHERE j.status = 'running' AND j.lease_until != '' AND j.lease_until < ?", (stamp,))
        counts = g.db.all("SELECT kind, status, COUNT(*) AS n FROM jobs GROUP BY kind, status ORDER BY kind")
        from ..progress import plain_error
        return render_template("founders/health.html", failed=failed, stuck=stuck, counts=counts, step_words=STEP_WORDS, plain=plain_error)

    @app.post("/founders/jobs/<job_id>/retry")
    @founders_only
    def founders_retry(job_id):
        from .. import clock
        job = g.db.one("SELECT * FROM jobs WHERE id = ? AND status IN ('failed', 'running')", (job_id,))
        if not job:
            abort(404)
        g.db.update("jobs", {"id": job_id}, {"status": "queued", "attempts": 0, "run_at": clock.utcnow().isoformat(timespec="seconds")})
        g.db.audit("job_retried", g.user["email"], event_id=job["event_id"], kind=job["kind"])
        flash("Queued again.")
        return redirect("/founders/health")

    @app.post("/founders/delete")
    @founders_only
    def founders_delete():
        """Delete on a formal request. The exact name must be typed; everything is removed, files too. Only an audit note stays."""
        kind, target_id, typed = request.form.get("kind"), request.form.get("id", ""), request.form.get("confirm", "").strip()
        if kind == "event":
            row = g.db.one("SELECT * FROM events WHERE id = ?", (target_id,))
        elif kind == "org":
            row = g.db.one("SELECT * FROM organizations WHERE id = ?", (target_id,))
        else:
            abort(400)
        if not row:
            abort(404)
        if typed != row["name"]:
            flash(f"Nothing was deleted: type the exact name “{row['name']}” to confirm.")
            return redirect("/founders/events" if kind == "event" else "/founders")
        from .. import erase
        if kind == "event":
            erase.event(g.db, row["id"])
        else:
            erase.organization(g.db, row["id"])
        g.db.audit(f"{kind}_deleted_on_request", g.user["email"], name=row["name"])
        flash(f"“{row['name']}” and everything in it was deleted.")
        return redirect("/founders")
