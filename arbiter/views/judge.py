"""The judging room: the recommended teams, every team's report, flags, and the judge's own scores."""
from __future__ import annotations

import io
import json

from flask import abort, flash, g, jsonify, redirect, render_template, request, send_file

from .. import certdesign, events as ev, files, mail, people, ranking, reports, student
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
        return ranking.scored_by(g.db, event, g.user["email"])     # every criterion scored (a blank one is not done)

    @app.get("/judge/<slug>")
    @login_required
    def judge_home(slug):
        event = room(slug)
        jp = ranking.panel(g.db, event)
        ranked_by_scores = bool(jp["final"])
        me = next((j for j in jp["judges"] if j["email"] == g.user["email"]), None)
        return render_template("judge/home.html", event=event, o=reports.overview(g.db, event), room=reports.room(g.db, event),
                               scored=my_scored(event), mine=reports.judge_totals(g.db, event, g.user["email"]), tab="home",
                               moves=recent_moves(g.db, event), judges_n=jp["active"], judges_finished=jp["submitted"],
                               ranked_by_scores=ranked_by_scores, jp=jp, me_judge=me,
                               finals={tid: ranking.shown(v) for tid, v in jp["final"].items()},
                               cert=student.settings(event).get("cert") or {}, certs_made=g.db.value(
                                   "SELECT COUNT(*) AS n FROM certificates WHERE event_id = ? AND kind = 'official'", (event["id"],), 0)
                               if event["status"] == "closed" else 0)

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
        rows = ranking.order(g.db, event)                         # computed once: the place, prev/next and the next to score
        view = reports.team_view(g.db, event, team, rows)
        done = my_scored(event)
        order = [r["team"] for r in rows]
        nxt = next((t for t in order if t["id"] not in done and t["id"] != team["id"]), None)
        i = next((k for k, t in enumerate(order) if t["id"] == team["id"]), None)
        prev_t = order[i - 1] if i else None
        next_t = order[i + 1] if i is not None and i + 1 < len(order) else None
        me = g.db.one("SELECT submitted_at, skipped_at FROM event_judges WHERE event_id = ? AND email = ?", (event["id"], g.user["email"]))
        return render_template("judge/team.html", event=event, v=view, scored=team["id"] in done, tab="team", next_team=nxt,
                               sealed="submitted" if me and me["submitted_at"] else ("skipped" if me and me["skipped_at"] else ""),
                               prev_t=prev_t, next_t=next_t, pos=(i + 1) if i is not None else None, n_teams=len(order), done_n=len(done),
                               criteria=g.db.all("SELECT * FROM criteria WHERE event_id = ? ORDER BY position", (event["id"],)),
                               mine={r["criterion_id"]: r for r in g.db.all(
                                   "SELECT * FROM judge_scores WHERE event_id = ? AND team_id = ? AND judge_email = ?",
                                   (event["id"], team["id"], g.user["email"]))})

    @app.get("/judge/<slug>/t/<team_slug>/questions")
    @login_required
    def judge_questions(slug, team_slug):
        """The question sheet (1 Dec, boss): one page to keep open while the team presents: what it is, Arbiter's verdict, the
        strengths and things to weigh, and only the questions this judge picked (remembered on their device), each with what a
        strong and a worrying answer sound like, and a tick for 'asked'."""
        event = room(slug)
        team = team_in(event, team_slug)
        view = reports.team_view(g.db, event, team)
        return render_template("judge/questions.html", event=event, v=view, tab="team")

    @app.post("/judge/<slug>/t/<team_slug>/score")
    @login_required
    def judge_score(slug, team_slug):
        event = room(slug, scoring=True)
        team = team_in(event, team_slug)
        if event["status"] in ("results", "closed"):
            abort(403, "Results are out; scores can no longer change.")
        me = g.db.one("SELECT submitted_at, skipped_at FROM event_judges WHERE event_id = ? AND email = ?", (event["id"], g.user["email"]))
        if me and me["submitted_at"]:                           # 9 Dec (boss): submitted scores are locked
            abort(403, "You've submitted your scores, so they're locked. Ask an organizer to reopen them if you need to change one.")
        if me and me["skipped_at"]:
            abort(403, "The organizers are continuing without your scores. Ask them to count you again to score.")
        bad = []
        for c in g.db.all("SELECT * FROM criteria WHERE event_id = ? ORDER BY position", (event["id"],)):
            raw = request.form.get(f"s_{c['id']}", "").strip()
            if raw == "":
                continue
            try:
                value = max(0, min(10, int(raw)))
            except ValueError:                                 # 11 Dec (audit BUG-012): never dropped silently
                bad.append(c["name"])
                continue
            note = request.form.get(f"n_{c['id']}", "").strip()[:1000]
            old = g.db.one("SELECT id FROM judge_scores WHERE event_id = ? AND team_id = ? AND judge_email = ? AND criterion_id = ?",
                           (event["id"], team["id"], g.user["email"], c["id"]))
            if old:
                g.db.update("judge_scores", {"id": old["id"]}, {"score": value, "note": note, "updated_at": now()})
            else:
                g.db.insert("judge_scores", {"id": new_id(), "event_id": event["id"], "team_id": team["id"], "judge_email": g.user["email"],
                                             "criterion_id": c["id"], "score": value, "note": note, "created_at": now(), "updated_at": now()})
        if bad:
            flash(f"Not saved: {', '.join(bad)}. A score is a whole number from 0 to 10. Your other scores for this team are saved.")
            return redirect(f"/judge/{slug}/t/{team_slug}#score")
        flash("Your scores for this team are saved.")
        done = my_scored(event)
        teams = [r["team"] for r in ranking.order(g.db, event)]
        if teams and all(t["id"] in done for t in teams):     # every team scored: next is submitting them
            flash("You've scored every team. Check your scores, then submit them. Nobody sees any judge's scores until "
                  "every judge has submitted.")
            return redirect(f"/judge/{slug}#publish")
        if request.form.get("go") == "next":                    # "Save and go to the next team": the next one you haven't scored
            nxt = next((t for t in teams if t["id"] not in done), None)
            return redirect(f"/judge/{slug}/t/{nxt['slug']}" if nxt else f"/judge/{slug}#ranking")
        return redirect(f"/judge/{slug}/t/{team_slug}#score")

    @app.post("/judge/<slug>/submit")
    @login_required
    def judge_submit(slug):
        """9 Dec (boss): the judge submits their scores. They lock; when the last judge submits, the scores are revealed to
        everyone, normalised, and the ranking follows them."""
        event = room(slug, scoring=True)
        if event["status"] != "judging":
            abort(400, "Scores are submitted while judging is on.")
        try:
            p = ranking.submit(g.db, event, g.user["email"])
        except ValueError as e:
            flash(str(e))
            return redirect(f"/judge/{slug}#publish")
        if p["revealed"]:
            flash("Every judge has submitted. The ranking now follows the judges' normalised scores. Check it, then publish the results.")
        else:
            flash(f"Your scores are submitted and locked. Waiting for {len(p['waiting'])} more judge"
                  f"{'s' if len(p['waiting']) != 1 else ''}: nobody sees any scores until every judge has submitted.")
        return redirect(f"/judge/{slug}#publish")

    @app.get("/judge/<slug>/publish")
    @login_required
    def judge_publish_check(slug):
        """4 Dec (boss): the final check. A warning that the order can't change after this, the ranking as it will be published
        (9 Dec: the normalised scores, the plain average and every judge's own total), "Publish anyway" or go back."""
        event = room(slug, scoring=True)
        if event["status"] != "judging":
            return redirect(f"/judge/{slug}#publish")
        rows, p = ranking.publish_rows(g.db, event, g.user["email"])
        if not p["can_publish"] or not p["active"]:
            flash("Every judge submits their scores first; then the results can be published.")
            return redirect(f"/judge/{slug}#publish")
        return render_template("judge/publish.html", event=event, org=None, rows=rows, jp=p, left=0,
                               action=f"/judge/{slug}/publish", tab="home")

    @app.post("/judge/<slug>/publish")
    @login_required
    def judge_publish(slug):
        """4 Dec (boss): a judge publishes the judgment. 9 Dec: only once every judge has submitted their scores (the
        organizer can continue without a judge who never came); the ranking is the normalised scores."""
        event = room(slug, scoring=True)
        if event["status"] in ("results", "closed"):
            flash("The results are already published.")
            return redirect(f"/judge/{slug}")
        if event["status"] != "judging":
            abort(400, "Results can be published once judging has started.")
        p = ranking.panel(g.db, event)
        me = next((j for j in p["judges"] if j["email"] == g.user["email"]), None)
        if not me or not me["counted"] or not p["can_publish"]:
            flash("Every judge submits their scores first; then the results can be published."
                  + (f" Waiting for: {', '.join(j['name'] for j in p['waiting'])}." if p["waiting"] else ""))
            return redirect(f"/judge/{slug}#publish")
        org = g.db.one("SELECT * FROM organizations WHERE id = ?", (event["org_id"],))
        made, sent = student.publish(g.db, event, org, g.user["email"], "judge")
        flash("The results are published. The leaderboard is live and every participant can see their result"
              + (f"; {sent} participant{'s are' if sent != 1 else ' is'} being emailed" if sent else "")
              + ". Last step: publish the certificates.")
        return redirect(f"/judge/{slug}#certificates")

    @app.get("/judge/<slug>/certificates")
    @login_required
    def judge_certificates_page(slug):
        """4 Dec (boss): the judges' Certificates page: after the results, the design (upload a blank template or a finished
        certificate; Arbiter reads it and places everything), publishing, then every team's published certificates."""
        event = room(slug)
        cert = student.settings(event).get("cert") or {}
        can_edit = bool(g.as_judge) and event["status"] in student.AFTER and not student.certs_out(event)
        return render_template("judge/certificates.html", event=event, tab="certificates", cert=cert,
                               cd_base=f"/judge/{slug}/certificates", cd_edit=can_edit, cd_ver=certdesign.version(cert),
                               cert_teams=student.certificate_teams(g.db, event) if student.certs_out(event) else [],
                               files_base=f"/judge/{slug}/certificates", judge_mode=bool(g.as_judge),
                               people=len(student.participants(g.db, event)),
                               samples=student.final_samples(g.db, event) if cert.get("template_key") and not student.certs_out(event) else [],
                               mailp=mail.progress(g.db, event["id"], ("certificate",)) if cert.get("published_at") else None)

    @app.post("/judge/<slug>/certificates")
    @login_required
    def judge_certificates(slug):
        """4 Dec (boss): after the results, a judge can publish every participant's certificate too (the last step). With no
        design uploaded yet, the judge uploads one here first (a blank template or a finished certificate), checks the sample,
        then presses Publish certificates."""
        event = room(slug, scoring=True)
        org = g.db.one("SELECT * FROM organizations WHERE id = ?", (event["org_id"],))
        back = f"/judge/{slug}/certificates"
        do = request.form.get("do", "")
        if do in ("upload", "layout") and (event["status"] not in student.AFTER or student.certs_out(event)):
            abort(400, "The design can be changed here after the results and before the certificates are published.")
        if do == "upload":
            upload = request.files.get("template")
            problem = student.save_template(g.db, event, upload.read(student.TEMPLATE_MAX + 1) if upload else b"")
            if not problem:
                g.db.audit("certificates_upload", g.user["email"], org_id=org["id"], event_id=event["id"], role="judge")
                flash(certdesign.read_upload(g.db, event))
            else:
                flash(problem)
            return jsonify(next=back) if request.headers.get("X-CD-Upload") else redirect(back + "#cd")
        if do == "layout":
            conf = student.settings(event)
            conf["cert"] = certdesign.apply_erase_colours(g.db, certdesign.layout_from_form(request.form, conf.get("cert") or {}))
            g.db.update("events", {"id": event["id"]}, {"settings": json.dumps(conf), "updated_at": now()})
            g.db.audit("certificates_layout", g.user["email"], org_id=org["id"], event_id=event["id"], role="judge")
            flash("Saved. The sample shows a name, the award and Arbiter's QR code in place.")
            return redirect(back + "#cd")
        if do in ("own", "finish"):                          # 4 Dec (boss): the organizers give their own certificates
            try:
                if do == "own":
                    on = request.form.get("on") == "1"
                    student.set_own_certificates(g.db, event, on, g.user["email"], "judge")
                    flash("Arbiter won't make official certificates: the organizers give their own." if on
                          else "Arbiter will make the official certificates.")
                else:
                    student.finish_without_certificates(g.db, event, org, g.user["email"], "judge")
                    flash("The hackathon is over. The results are published; the organizers give the official certificates themselves.")
            except ValueError as e:
                flash(str(e))
            return redirect(back + "#publish-certs")
        if do != "publish":
            abort(400)
        try:
            made, sent = student.publish_certificates(g.db, event, org, g.user["email"], "judge")
        except ValueError as e:
            flash(str(e))
        else:
            flash(f"Certificates published: {made} issued, one for every participant in their own name. {sent} participant"
                  f"{'s are' if sent != 1 else ' is'} being emailed their certificate, and anyone can verify one by its code or QR. "
                  "The hackathon is over.")
        return redirect(back + "#issued")

    @app.get("/judge/<slug>/certificates/t/<team_slug>")
    @login_required
    def judge_certificates_team(slug, team_slug):
        """4 Dec (boss): one team's published certificates, one per member."""
        event = room(slug)
        if not student.certs_out(event):
            abort(404)
        row = next((r for r in student.certificate_teams(g.db, event) if r["team"].get("slug") == team_slug), None)
        if not row:
            abort(404)
        cert = student.settings(event).get("cert") or {}
        return render_template("certs/team.html", org=None, event=event, tab="certificates", row=row, cd_ver=certdesign.version(cert),
                               files_base=f"/judge/{slug}/certificates", back=f"/judge/{slug}/certificates#issued")

    @app.get("/judge/<slug>/certificates/<code>.<kind>")
    @login_required
    def judge_certificate_file(slug, code, kind):
        event = room(slug)
        if not student.certs_out(event):
            abort(404)
        got = student.certificate_file(g.db, event, code, kind, request.args.get("w", 0, type=int))
        if not got:
            abort(404)
        data, mime, name = got
        return send_file(io.BytesIO(data), mimetype=mime, as_attachment=kind == "pdf", download_name=name,
                         max_age=86400 if request.args.get("v") else 0)

    @app.get("/judge/<slug>/certificates/preview.png")
    @login_required
    def judge_certificate_preview(slug):
        event = room(slug)
        org = g.db.one("SELECT * FROM organizations WHERE id = ?", (event["org_id"],))
        from .. import cards
        return send_file(io.BytesIO(cards.png(student.preview_certificate(g.db, event, org, request.args.get("u", "")))), mimetype="image/png",
                         max_age=86400 if request.args.get("v") else 0)

    @app.post("/judge/<slug>/move")
    @login_required
    def judge_move(slug):
        event = room(slug)
        role = "judge" if g.as_judge else "organizer"           # an organizer viewing the room moves as an organizer
        return move_team(g.db, event, request.form, g.user["email"], role, f"/judge/{slug}")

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


def wants_json() -> bool:
    """The drag-and-drop ranking posts with fetch (CSRF token in the X-CSRF-Token header) and wants JSON back, not a redirect."""
    return bool(request.headers.get("X-CSRF-Token")) or "application/json" in request.headers.get("Accept", "")


def recent_moves(db, event, limit: int = 12) -> list[dict]:
    """The latest changes to the shared order, with people's names: who, their role, which team, from → to, when (HH:MM)."""
    recent = ranking.moves(db, event, limit)
    emails = sorted({m["by_email"] for m in recent})
    names = {u["email"]: u["name"] for u in db.all(                 # one query for everyone who moved a team, not one per person
        f"SELECT email, name FROM users WHERE email IN ({','.join('?' * len(emails))})", tuple(emails))} if emails else {}
    out = []
    for m in recent:
        who = names.get(m["by_email"]) or m["by_email"].split("@")[0]
        out.append({"who": who, "role": m["role"], "team": m["project_name"] or m["name"] or "", "team_id": m["team_id"],
                    "from": m["from_rank"], "to": m["to_rank"], "at": (m["created_at"] or "")[11:16],
                    "initials": "".join(w[0] for w in who.split()[:2]).upper() or "?"})
    return out


def ranking_state(db, event, **extra) -> dict:
    """The shared order as the server has it (the client reconciles its optimistic order with this), plus recent moves."""
    rows = ranking.order(db, event)
    out_moves = recent_moves(db, event)
    return {"ok": True, "moved": any(r["g"] and r["g"]["human_rank"] for r in rows),
            "order": [{"id": r["team"]["id"], "slug": r["team"]["slug"], "rank": r["rank"],
                       "ai_rank": (r["g"] or {}).get("ai_rank") or 0} for r in rows],
            "moves": out_moves, **extra}


def move_team(db, event, form, email, role, back):
    """Shared by judges and organizers: move one team to a place, or go back to Arbiter's order.
    A form POST gets a redirect; a fetch from the drag-and-drop list gets JSON (see wants_json)."""
    js = wants_json()
    if event["status"] in ("results", "closed"):
        if js:
            return jsonify({"ok": False, "error": "Results are out; the order can no longer change."}), 403
        abort(403, "Results are out; the order can no longer change.")
    if ranking.by_scores(db, event):                            # 4 Dec (boss): the judges' scores are the ranking now
        msg = "The ranking follows the judges' scores now. Change a score to change the order."
        if js:
            return jsonify({**ranking_state(db, event), "ok": False, "error": msg}), 409
        flash(msg)
        return redirect(back + "#ranking")
    if form.get("do") == "reset":
        ranking.reset(db, event, email, role)
        if js:
            return jsonify(ranking_state(db, event, reset=True))
        flash("Back to Arbiter's order. Earlier moves stay in the history.")
        return redirect(back + "#ranking")
    team = db.one("SELECT * FROM teams WHERE id = ? AND event_id = ?", (form.get("team_id", ""), event["id"]))
    try:
        to = int(form.get("to", ""))
    except ValueError:
        to = 0
    if not team or to < 1:
        if js:
            return jsonify({"ok": False, "error": "Choose a team and a place (1 or more)."}), 400
        flash("Choose a team and a place (1 or more).")
        return redirect(back + "#ranking")
    frm, to = ranking.move(db, event, team["id"], to, email, role)
    if js:
        return jsonify(ranking_state(db, event, team_id=team["id"], **{"from": frm, "to": to}))
    flash(f"{team['project_name'] or team['name']} moved from #{frm} to #{to}. Your order now decides.")
    return redirect(back + f"#team-{team['slug']}")
