"""Organizer pages for a running hackathon: teams and live progress, each team's report beside the judges' scores,
announcements, starting judging, results with awards, and a CSV export."""
from __future__ import annotations

import csv
import io
import json

from flask import Response, abort, flash, g, jsonify, redirect, render_template, request, send_file

from .. import cards, certdesign, engine, files, mail, people, ranking, reports, student, teams as tm
from ..auth import login_required
from ..db import new_id, now


def judges_view(db, event: dict) -> dict:
    """Per team: each judge's weighted 0-100, the plain average and the final (normalised) score. 9 Dec (boss): nothing
    until every judge has submitted (organizers don't see the scores early either), then only the judges who count."""
    p = ranking.panel(db, event)
    if not p["revealed"]:
        return {}
    out = {}
    for tid, per in p["per"].items():
        out[tid] = {"judges": per, "average": ranking.shown(p["raw"][tid]), "count": len(per),
                    "final": ranking.shown(p["final"].get(tid))}
    return out


CERT_ACTIONS = ("upload", "remove", "layout", "turn", "own", "finish", "publish_certs", "create_all", "email_results", "feedback")
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value):
    """11 Dec (audit BUG-014): a team chooses its own name, project and links, and Excel or Sheets would RUN a cell that starts
    like a formula (=HYPERLINK(...) can phish the organizer or leak the sheet). Such text gets a leading ' so it stays text.
    Numbers (an Arbiter score) are left as they are."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        try:
            float(value)
            return value
        except ValueError:
            return "'" + value
    return value


def waiting_note(p: dict) -> str:
    names = ", ".join(j["name"] for j in p["waiting"])
    return (f"Every judge submits their scores before the results are published. Waiting for {len(p['waiting'])} of "
            f"{p['active']}: {names}. A judge who can't come? Press Continue without them.")


def register(app):
    def mine(slug, event_slug):
        org = people.org_for_member(g.db, g.user["id"], slug)
        if not org or org["status"] != "approved":
            abort(404)
        event = g.db.one("SELECT * FROM events WHERE slug = ? AND org_id = ?", (event_slug, org["id"]))
        if not event:
            abort(404)
        return org, event

    def team_rows(event):
        """Every team of the hackathon with its numbers, for the teams page, the results and the CSV. 11 Dec (audit BUG-010):
        six queries for the whole hackathon. It was seven per team: 1,400 round trips for 200 teams, which at 210 ms each
        (Oregon to Singapore) was the 296-second page in the audit."""
        eid = event["id"]
        jv = judges_view(g.db, event)
        reps = engine.latest_reports(g.db, eid)
        members = {r["team_id"]: r["n"] for r in g.db.all(
            "SELECT m.team_id, COUNT(*) AS n FROM team_members m JOIN teams t ON t.id = m.team_id WHERE t.event_id = ? "
            "GROUP BY m.team_id", (eid,))}
        subs = {r["team_id"]: r for r in g.db.all(
            "SELECT s.team_id, SUM(CASE WHEN s.status = 'submitted' THEN 1 ELSE 0 END) AS submitted, "
            "SUM(CASE WHEN s.late = 1 THEN 1 ELSE 0 END) AS late FROM submissions s JOIN teams t ON t.id = s.team_id "
            "WHERE t.event_id = ? GROUP BY s.team_id", (eid,))}
        commits = {r["team_id"]: r for r in g.db.all(
            "SELECT c.team_id, COUNT(*) AS n, MAX(c.committed_at) AS last FROM commits c JOIN teams t ON t.id = c.team_id "
            "WHERE t.event_id = ? GROUP BY c.team_id", (eid,))}
        short = {r["team_id"]: {"rank": r["rank"]} for r in g.db.all("SELECT team_id, rank FROM shortlist WHERE event_id = ?", (eid,))}
        rows = []
        for t in g.db.all("SELECT * FROM teams WHERE event_id = ? ORDER BY created_at", (eid,)):
            rep = reps.get(t["id"])
            data = (rep or {}).get("data") or {}
            sub, com = subs.get(t["id"]) or {}, commits.get(t["id"]) or {}
            rows.append({**t, "members": members.get(t["id"], 0),
                         "submitted": int(sub.get("submitted") or 0), "late": int(sub.get("late") or 0),
                         "commits": com.get("n", 0), "last_commit": com.get("last") or "", "score": (rep or {}).get("score"),
                         "deep": (rep or {}).get("kind") == "deep", "summary": data.get("plain_summary", ""),
                         "flags": [f for f in data.get("flags") or [] if f.get("severity") == "warn"],
                         "judges": jv.get(t["id"]), "shortlist": short.get(t["id"])})
        return rows

    @app.get("/org/<slug>/e/<event_slug>/teams")
    @login_required
    def org_teams(slug, event_slug):
        org, event = mine(slug, event_slug)
        rows = team_rows(event)
        if event["status"] in ("judging", "results", "closed"):
            rows.sort(key=lambda r: -(r["score"] if r["score"] is not None else -1))
        progress = {"jobs": g.db.value("SELECT COUNT(*) AS n FROM jobs WHERE event_id = ? AND status IN ('queued', 'running')", (event["id"],), 0),
                    "failed": g.db.value("SELECT COUNT(*) AS n FROM jobs WHERE event_id = ? AND status = 'failed'", (event["id"],), 0),
                    "reviewed": sum(1 for r in rows if r["score"] is not None)}
        phases = (g.db.all("SELECT * FROM phases WHERE event_id = ? AND deadline != '' ORDER BY position, deadline", (event["id"],))
                  if event["status"] in ("ready", "live") else [])
        return render_template("org/teams.html", org=org, event=event, rows=rows, progress=progress, tab="teams", phases=phases,
                               ready=bool(json.loads(event["settings"] or "{}").get("reports_ready")))

    @app.post("/org/<slug>/e/<event_slug>/teams/add")
    @login_required
    def org_add_teams(slug, event_slug):
        org, event = mine(slug, event_slug)
        from .. import teams as tm
        added, problems = tm.add_teams_by_organizer(g.db, event, g.user, request.form.get("lines", ""))
        if added:
            flash(f"Added {len(added)} team{'s' if len(added) != 1 else ''}: {', '.join(added)}.")
        for p in problems[:20]:
            flash(p)
        return redirect(f"/org/{slug}/e/{event_slug}/teams")

    @app.get("/org/<slug>/e/<event_slug>/t/<team_slug>")
    @login_required
    def org_team(slug, event_slug, team_slug):
        org, event = mine(slug, event_slug)
        team = g.db.one("SELECT * FROM teams WHERE event_id = ? AND slug = ?", (event["id"], team_slug))
        if not team:
            abort(404)
        crit = g.db.all("SELECT * FROM criteria WHERE event_id = ? ORDER BY position", (event["id"],))
        jp = ranking.panel(g.db, event)
        counted = {j["email"] for j in jp["judges"] if j["counted"]}
        scores = [s for s in g.db.all("SELECT * FROM judge_scores WHERE event_id = ? AND team_id = ? ORDER BY judge_email",
                                      (event["id"], team["id"])) if s["judge_email"] in counted] if jp["revealed"] else []
        return render_template("org/team.html", org=org, event=event, v=reports.team_view(g.db, event, team), tab="teams",
                               criteria=crit, scores=scores, jv=judges_view(g.db, event).get(team["id"]), jp=jp)

    @app.post("/org/<slug>/e/<event_slug>/announce")
    @login_required
    def org_announce(slug, event_slug):
        org, event = mine(slug, event_slug)
        title, body = request.form.get("title", "").strip()[:160], request.form.get("body", "").strip()[:4000]
        if not title:
            flash("An announcement needs a title.")
            return redirect(f"/org/{slug}/e/{event_slug}/teams")
        g.db.insert("announcements", {"id": new_id(), "event_id": event["id"], "title": title, "body": body,
                                      "created_by": g.user["id"], "created_at": now()})
        if request.form.get("email") == "1":
            emails = {r["email"] for r in g.db.all("SELECT u.email FROM team_members m JOIN users u ON u.id = m.user_id "
                                                   "JOIN teams t ON t.id = m.team_id WHERE t.event_id = ?", (event["id"],))}
            for e in sorted(emails):
                mail.send(g.db, e, f"{event['name']}: {title}",
                          f"{body}\n\nOpen your hackathon page: {mail.base_url()}/e/{event['slug']}/team\n\n{org['name']}, with Arbiter",
                          kind="announcement", org_id=org["id"], event_id=event["id"])
        flash("Announcement posted." + (f" Emailed to every participant ({len(emails)})." if request.form.get("email") == "1" else ""))
        return redirect(f"/org/{slug}/e/{event_slug}/teams")

    @app.post("/org/<slug>/e/<event_slug>/t/<team_slug>/paid")
    @login_required
    def org_mark_paid(slug, event_slug, team_slug):
        org, event = mine(slug, event_slug)
        status = request.form.get("status")
        if status not in ("paid", "waived", "unpaid"):
            abort(400)
        team = g.db.one("SELECT * FROM teams WHERE event_id = ? AND slug = ?", (event["id"], team_slug))
        if not team:
            abort(404)
        g.db.update("teams", {"id": team["id"]}, {"paid_status": status})
        g.db.audit("team_payment", g.user["email"], org_id=org["id"], event_id=event["id"], team=team["name"], status=status)
        return redirect(f"/org/{slug}/e/{event_slug}/teams")

    @app.post("/org/<slug>/e/<event_slug>/t/<team_slug>/manage")
    @login_required
    def org_manage_team(slug, event_slug, team_slug):
        """11 Dec (audit BUG-016): withdraw a team, bring it back, or take a person out of it, from the team's page."""
        org, event = mine(slug, event_slug)
        team = g.db.one("SELECT * FROM teams WHERE event_id = ? AND slug = ?", (event["id"], team_slug))
        if not team:
            abort(404)
        do = request.form.get("do", "")
        if do in ("withdraw", "restore"):
            problem = tm.set_withdrawn(g.db, event, team, do == "withdraw", g.user["email"])
            done = (f"{team['name']} is withdrawn: Arbiter no longer judges or ranks it." if do == "withdraw"
                    else f"{team['name']} is back in the hackathon.")
        elif do == "remove_member":
            problem = tm.remove_member(g.db, event, team, request.form.get("user_id", ""), g.user["email"])
            done = "Removed from the team. They can join another team now."
        else:
            problem, done = "That action isn't known. Please reload the page and try again.", ""
        flash(problem or done)
        return redirect(f"/org/{slug}/e/{event_slug}/t/{team_slug}")

    @app.post("/org/<slug>/e/<event_slug>/deadline")
    @login_required
    def org_extend_deadline(slug, event_slug):
        """11 Dec (audit BUG-016): give the teams more time, before the deadline passes."""
        from .. import events as ev
        org, event = mine(slug, event_slug)
        phase = g.db.one("SELECT * FROM phases WHERE event_id = ? AND id = ?", (event["id"], request.form.get("phase_id", "")))
        if not phase:
            abort(404)
        new = request.form.get("deadline", "")
        problem = ev.extend_deadline(g.db, event, phase, new, g.user["email"])
        if not problem and request.form.get("announce") == "1":
            from .. import clock
            g.db.insert("announcements", {"id": new_id(), "event_id": event["id"], "title": f"More time: {phase['name']}",
                                          "body": f"The deadline for {phase['name']} is now {clock.pretty(new)}.",
                                          "created_by": g.user["id"], "created_at": now()})
        flash(problem or f"The deadline for {phase['name']} is now {new.replace('T', ' ')}.")
        return redirect(f"/org/{slug}/e/{event_slug}/teams")

    @app.post("/org/<slug>/e/<event_slug>/start-judging")
    @login_required
    def org_start_judging(slug, event_slug):
        org, event = mine(slug, event_slug)
        if event["status"] not in ("ready", "live"):
            abort(400, "Judging can only start while the hackathon is open or running.")
        if request.form.get("confirm") != "yes":
            abort(400, "Please confirm.")
        engine.start_judging(g.db, event, code=request.form.get("code", "deadline"))
        flash("Judging has started. Arbiter is reading and testing every team now.")
        return redirect(f"/progress/{event_slug}")

    @app.get("/org/<slug>/e/<event_slug>/judging")
    @login_required
    def org_judging(slug, event_slug):
        """1 Dec (boss): the page the deadline email opens. Who submitted, who changed code after the deadline, who hasn't;
        which code to judge; and the Start judging now button with exactly what happens next."""
        org, event = mine(slug, event_slug)
        if event["status"] in ("judging", "results", "closed"):
            return redirect(f"/progress/{event_slug}")
        from .. import progress
        return render_template("org/judging.html", org=org, event=event, s=progress.submissions(g.db, event), tab="teams")

    @app.get("/org/<slug>/e/<event_slug>/results")
    @login_required
    def org_results(slug, event_slug):
        org, event = mine(slug, event_slug)
        place = {r["team"]["id"]: r for r in ranking.order(g.db, event)}          # the human order decides (Arbiter's until moved)
        rows = [{**r, "rank": place[r["id"]]["rank"] if r["id"] in place else 10**6, "g": (place.get(r["id"]) or {}).get("g")}
                for r in team_rows(event)]
        rows.sort(key=lambda r: r["rank"])
        prizes = g.db.all("SELECT * FROM prizes WHERE event_id = ? ORDER BY position", (event["id"],))
        awards = {}
        for a in g.db.all("SELECT * FROM awards WHERE event_id = ?", (event["id"],)):
            awards.setdefault(a["team_id"], []).append(a)
        jp = ranking.panel(g.db, event)
        return render_template("org/results.html", org=org, event=event, rows=rows, prizes=prizes, awards=awards, tab="results",
                               moved=ranking.human_moved(g.db, event), moves=ranking.moves(g.db, event),
                               by_scores=bool(jp["final"]), jp=jp)

    @app.post("/org/<slug>/e/<event_slug>/judge-scores")
    @login_required
    def org_judge_scores(slug, event_slug):
        """9 Dec (boss): the organizer's controls for one judge while judging: reopen their submitted scores, continue without
        a judge who never came, or count them again."""
        org, event = mine(slug, event_slug)
        if event["status"] != "judging":
            abort(400, "Judges' scores can be reopened or left out only while judging is on.")
        try:
            flash(ranking.set_judge(g.db, event, request.form.get("email", "").strip().lower(), request.form.get("do", ""), g.user["email"]))
        except ValueError as e:
            flash(str(e))
        return redirect(f"/org/{slug}/e/{event_slug}/results#judges")

    @app.post("/org/<slug>/e/<event_slug>/move")
    @login_required
    def org_move(slug, event_slug):
        org, event = mine(slug, event_slug)
        from .judge import move_team
        return move_team(g.db, event, request.form, g.user["email"], "organizer", f"/org/{slug}/e/{event_slug}/results")

    @app.post("/org/<slug>/e/<event_slug>/results")
    @login_required
    def org_results_save(slug, event_slug):
        org, event = mine(slug, event_slug)
        if event["status"] not in ("judging", "results"):
            abort(400, "Results can be given once judging has started, and not after the hackathon is over.")
        prizes = {p["id"]: p for p in g.db.all("SELECT * FROM prizes WHERE event_id = ?", (event["id"],))}
        teams = {t["id"] for t in g.db.all("SELECT id FROM teams WHERE event_id = ?", (event["id"],))}
        g.db.run("DELETE FROM awards WHERE event_id = ?", (event["id"],))
        for key in request.form:
            if key.startswith("award_"):
                team_id = key[6:]
                for prize_id in request.form.getlist(key):
                    if team_id in teams and prize_id in prizes:
                        g.db.insert("awards", {"event_id": event["id"], "team_id": team_id, "prize_id": prize_id,
                                               "label": prizes[prize_id]["name"], "created_at": now()})
        if request.form.get("do") == "publish":                # 4 Dec (boss): prizes saved, then the final check (nothing published yet)
            return redirect(f"/org/{slug}/e/{event_slug}/publish")
        flash("Saved.")
        return redirect(f"/org/{slug}/e/{event_slug}/results")

    @app.get("/org/<slug>/e/<event_slug>/publish")
    @login_required
    def org_publish_check(slug, event_slug):
        """The final check: the warning, the ranking exactly as it will be published, "Publish anyway" or go back to the scores.
        9 Dec (boss): only once every judge has submitted (or the organizer continued without them)."""
        org, event = mine(slug, event_slug)
        if event["status"] != "judging":
            return redirect(f"/org/{slug}/e/{event_slug}/results")
        rows, p = ranking.publish_rows(g.db, event)
        if not p["can_publish"]:
            flash(waiting_note(p))
            return redirect(f"/org/{slug}/e/{event_slug}/results#judges")
        return render_template("judge/publish.html", event=event, org=org, rows=rows, jp=p, left=0,
                               action=f"/org/{slug}/e/{event_slug}/publish", tab="results")

    @app.post("/org/<slug>/e/<event_slug>/publish")
    @login_required
    def org_publish(slug, event_slug):
        org, event = mine(slug, event_slug)
        if event["status"] != "judging":
            flash("The results are already published." if event["status"] in student.AFTER else "Results can be published once judging has started.")
            return redirect(f"/org/{slug}/e/{event_slug}/results")
        p = ranking.panel(g.db, event)
        if not p["can_publish"]:
            flash(waiting_note(p))
            return redirect(f"/org/{slug}/e/{event_slug}/results#judges")
        made, sent = student.publish(g.db, event, org, g.user["email"], "organizer")
        flash("Results are published. The leaderboard is live and every project has its permanent page, with its awards."
              + (f" {sent} participant{'s are' if sent != 1 else ' is'} being emailed the results; the certificates page shows"
                 " how many have gone out." if sent else "")
              + " Last step: publish the certificates.")
        return redirect(f"/org/{slug}/e/{event_slug}/certificates#publish-certs")

    # ---------------------------------------------------------------- certificates and feedback for teams (28 Nov)
    TEMPLATE_TYPES = {"image/png", "image/jpeg", "image/webp"}

    def save_settings(event, key, value):
        conf = student.settings(event)
        conf[key] = value
        g.db.update("events", {"id": event["id"]}, {"settings": json.dumps(conf), "updated_at": now()})

    @app.get("/org/<slug>/e/<event_slug>/certificates")
    @login_required
    def org_certificates(slug, event_slug):
        org, event = mine(slug, event_slug)
        conf = student.settings(event)
        people = student.participants(g.db, event)
        made = g.db.value("SELECT COUNT(*) AS n FROM certificates WHERE event_id = ? AND kind = 'official'", (event["id"],), 0)
        cert = conf.get("cert") or {}
        return render_template("org/certificates.html", org=org, event=event, tab="certificates", cert=cert,
                               cd_base=f"/org/{slug}/e/{event_slug}/certificates", cd_edit=True, cd_ver=certdesign.version(cert),
                               cert_teams=student.certificate_teams(g.db, event) if cert.get("published_at") else [],
                               files_base=f"/org/{slug}/e/{event_slug}/certificates",
                               samples=student.final_samples(g.db, event) if cert.get("template_key") and not cert.get("published_at") else [],
                               feedback=conf.get("feedback") or {}, people=len(people), made=made,
                               emailed=conf.get("results_emailed_at", ""), after=event["status"] in student.AFTER,
                               mailp=mail.progress(g.db, event["id"], ("certificate",)) if cert.get("published_at") else None)

    @app.post("/org/<slug>/e/<event_slug>/certificates")
    @login_required
    def org_certificates_save(slug, event_slug):
        org, event = mine(slug, event_slug)
        conf = student.settings(event)
        cert = dict(conf.get("cert") or {})
        do = request.form.get("do", "")
        if do not in CERT_ACTIONS:                              # 11 Dec (audit BUG-031): never a silent no-op
            flash("That action isn't known. Refresh the page and try again.")
            return redirect(f"/org/{slug}/e/{event_slug}/certificates")
        if do == "upload":
            upload = request.files.get("template")
            problem = student.save_template(g.db, event, upload.read(student.TEMPLATE_MAX + 1) if upload else b"")
            back = f"/org/{slug}/e/{event_slug}/certificates"
            if not problem:                                   # 4 Dec: Arbiter reads it (blank or finished) and places everything
                flash(certdesign.read_upload(g.db, event))
                g.db.audit("certificates_upload", g.user["email"], org_id=org["id"], event_id=event["id"])
            else:
                flash(problem)
            return jsonify(next=back) if request.headers.get("X-CD-Upload") else redirect(back + "#cd")
        elif do == "remove":
            cert.pop("template_key", None)
            for k in certdesign.PER_DESIGN:
                cert.pop(k, None)
            flash("Your design is removed. Certificates use Arbiter's design.")
        elif do == "layout":
            cert = certdesign.apply_erase_colours(g.db, certdesign.layout_from_form(request.form, cert))
            save_settings(event, "cert", cert)
            flash("Saved. The sample shows a name, the award and Arbiter's QR code in place."
                  + (" Already issued certificates show the change too." if cert.get("published_at") else ""))
            return redirect(f"/org/{slug}/e/{event_slug}/certificates#cd")
        elif do == "turn":
            cert["enabled"] = request.form.get("enabled") == "1"
            flash("Every team member can download their certificate after the results." if cert["enabled"] else "Certificates are off.")
        elif do in ("own", "finish"):                         # 4 Dec (boss): they give their own certificates
            try:
                if do == "own":
                    on = request.form.get("on") == "1"
                    student.set_own_certificates(g.db, event, on, g.user["email"], "organizer")
                    flash("Arbiter won't make official certificates: you give your own. Participants can still download Arbiter's "
                          "complimentary one, marked as not official." if on else "Arbiter will make the official certificates on your design.")
                else:
                    student.finish_without_certificates(g.db, event, org, g.user["email"], "organizer")
                    flash("The hackathon is over. The results are published; you give the official certificates yourselves.")
            except ValueError as e:
                flash(str(e))
            return redirect(f"/org/{slug}/e/{event_slug}/certificates#publish-certs")
        elif do == "publish_certs":                           # 4 Dec (boss): the last step, after the results
            try:
                made, sent = student.publish_certificates(g.db, event, org, g.user["email"], "organizer")
            except ValueError as e:
                flash(str(e))
            else:
                flash(f"Certificates published: {made} issued. {sent} participant{'s are' if sent != 1 else ' is'} being emailed "
                      "their certificate (this page shows how many have gone out), and anyone can verify one by its code or QR. "
                      "The hackathon is over.")
            return redirect(f"/org/{slug}/e/{event_slug}/certificates#publish-certs")
        elif do == "create_all":
            if not student.certs_out(event):
                flash("Publish the certificates first.")
            else:
                made = student.create_all_certificates(g.db, event)
                flash(f"Certificates are ready for every participant ({made} new). Each one downloads theirs from their Results page.")
        elif do == "email_results":
            if event["status"] not in student.AFTER:
                flash("Publish the results first.")
            elif conf.get("results_emailed_at"):
                flash("Every participant has already been emailed their results.")
            else:
                n = student.email_results(g.db, event, org)          # each participant at most once, even on a double click
                save_settings(event, "results_emailed_at", now())
                event = g.db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
                flash(f"{n} participant{'s are' if n != 1 else ' is'} being emailed their results." if n else
                      "Every participant has already been emailed their results.")
            return redirect(f"/org/{slug}/e/{event_slug}/certificates")
        elif do == "feedback":
            save_settings(event, "feedback", {"enabled": request.form.get("enabled") == "1"})
            flash("Each team will see its feedback after the results." if request.form.get("enabled") == "1" else "Feedback is off.")
            return redirect(f"/org/{slug}/e/{event_slug}/certificates")
        save_settings(event, "cert", cert)
        g.db.audit("certificates_" + (do or "save"), g.user["email"], org_id=org["id"], event_id=event["id"])
        return redirect(f"/org/{slug}/e/{event_slug}/certificates")

    @app.get("/org/<slug>/e/<event_slug>/certificates/<code>.<kind>")
    @login_required
    def org_certificate_file(slug, event_slug, code, kind):
        """1 Dec (boss): the organizer opens any issued certificate: the image to look at, the PDF to download."""
        org, event = mine(slug, event_slug)
        got = student.certificate_file(g.db, event, code, kind, request.args.get("w", 0, type=int))
        if not got:
            abort(404)
        data, mime, name = got
        # the URL carries the design's version (?v=), so a preview can be kept by the browser for a day (4 Dec)
        return send_file(io.BytesIO(data), mimetype=mime, as_attachment=kind == "pdf", download_name=name,
                         max_age=86400 if request.args.get("v") else 0)

    @app.get("/org/<slug>/e/<event_slug>/certificates/t/<team_slug>")
    @login_required
    def org_certificates_team(slug, event_slug, team_slug):
        """4 Dec (boss): one team's published certificates, one per member, each with its preview, PDF and check."""
        org, event = mine(slug, event_slug)
        row = next((r for r in student.certificate_teams(g.db, event) if r["team"].get("slug") == team_slug), None)
        if not row:
            abort(404)
        cert = student.settings(event).get("cert") or {}
        return render_template("certs/team.html", org=org, event=event, tab="certificates", row=row, cd_ver=certdesign.version(cert),
                               files_base=f"/org/{slug}/e/{event_slug}/certificates",
                               back=f"/org/{slug}/e/{event_slug}/certificates#issued")

    @app.get("/org/<slug>/e/<event_slug>/certificates/preview.png")
    @login_required
    def org_certificate_preview(slug, event_slug):
        org, event = mine(slug, event_slug)
        im = student.preview_certificate(g.db, event, org, request.args.get("u", ""))
        return send_file(io.BytesIO(cards.png(im)), mimetype="image/png", max_age=86400 if request.args.get("v") else 0)

    @app.get("/org/<slug>/e/<event_slug>/export.csv")
    @login_required
    def org_export(slug, event_slug):
        org, event = mine(slug, event_slug)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Team", "Project", "Members", "Repository", "Live site", "Rounds submitted", "Late", "Commits",
                    "Arbiter score", "Deep review", "Shortlist rank", "Judges' final score", "Judges' average", "Judges", "Flags", "Summary"])
        for r in team_rows(event):
            w.writerow([safe_cell(v) for v in [r["name"], r["project_name"], r["members"], r["repo_url"], r["live_url"], r["submitted"], r["late"], r["commits"],
                        "" if r["score"] is None else r["score"], "yes" if r["deep"] else "", (r["shortlist"] or {}).get("rank", ""),
                        (r["judges"] or {}).get("final", ""), (r["judges"] or {}).get("average", ""), (r["judges"] or {}).get("count", ""),
                        " | ".join(f["detail"] for f in r["flags"]), r["summary"]]])
        return Response(buf.getvalue().encode("utf-8-sig"), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{event["slug"]}-teams.csv"'})
