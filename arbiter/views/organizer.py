"""Organizer pages: the organization (hackathons, judge list, co-organizers) and the ten-section hackathon setup."""
from __future__ import annotations

import json

from flask import abort, flash, g, redirect, render_template, request

from .. import auth, events as ev, mail, people, quote
from ..auth import login_required
from ..db import new_id, now

LOCKED = ("live", "judging", "results", "closed")


def _form_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(request.form.get(name, default) or default)))
    except ValueError:
        return default


def _lines(text: str) -> list[str]:
    return [x.strip() for x in (text or "").replace(",", "\n").splitlines() if x.strip()]


def register(app):
    # ------------------------------------------------------------ helpers
    def my_org(slug, approved=False):
        org = people.org_for_member(g.db, g.user["id"], slug)
        if not org or org["status"] == "suspended":
            abort(404)
        if approved and org["status"] != "approved":
            abort(403, "Your organization is waiting for approval.")
        return org

    def my_event(slug, event_slug):
        org = my_org(slug, approved=True)
        event = g.db.one("SELECT * FROM events WHERE slug = ? AND org_id = ?", (event_slug, org["id"]))
        if not event:
            abort(404)
        return org, event

    def back_to(org, event, section):
        return redirect(f"/org/{org['slug']}/e/{event['slug']}/setup/{section}")

    def needs_new_quote(event):
        """A change that affects the price after a quote was asked for: the quote must be redone."""
        if event["status"] in ("quote_requested", "quoted"):
            g.db.update("events", {"id": event["id"]}, {"status": "draft", "updated_at": now()})
            g.db.run("UPDATE quotes SET status = 'superseded' WHERE event_id = ? AND status IN ('draft', 'sent')", (event["id"],))
            flash("This changes the price, so the quote was withdrawn. Ask for a new quote when you're ready.")

    # ------------------------------------------------------------ the organization
    @app.get("/org/<slug>")
    @login_required
    def org_home(slug):
        org = my_org(slug)
        events = g.db.all("SELECT e.*, (SELECT COUNT(*) FROM teams t WHERE t.event_id = e.id) AS teams "
                          "FROM events e WHERE e.org_id = ? ORDER BY e.created_at DESC", (org["id"],))
        judges = g.db.value("SELECT COUNT(*) AS n FROM org_judges WHERE org_id = ?", (org["id"],), 0)
        return render_template("org/home.html", org=org, events=events, judges_count=judges, tab="events")

    @app.post("/org/<slug>/events")
    @login_required
    def org_new_event(slug):
        org = my_org(slug, approved=True)
        name = request.form.get("name", "").strip()
        if len(name) < 3:
            flash("Please give the hackathon a name.")
            return redirect(f"/org/{slug}")
        event = people.create_event(g.db, org, g.user, name=name)
        return redirect(f"/org/{slug}/e/{event['slug']}/setup")

    @app.get("/org/<slug>/judges")
    @login_required
    def org_judges(slug):
        org = my_org(slug, approved=True)
        judges = g.db.all("SELECT j.*, (SELECT COUNT(*) FROM event_judges ej JOIN events e ON e.id = ej.event_id "
                          "WHERE ej.email = j.email AND e.org_id = j.org_id) AS events FROM org_judges j "
                          "WHERE j.org_id = ? ORDER BY j.name, j.email", (org["id"],))
        return render_template("org/judges.html", org=org, judges=judges, tab="judges")

    @app.post("/org/<slug>/judges")
    @login_required
    def org_add_judge(slug):
        org = my_org(slug, approved=True)
        if request.form.get("do") == "remove":
            people.remove_org_judge(g.db, org, request.form.get("email", ""), g.user["email"])
            return redirect(f"/org/{slug}/judges")
        email = request.form.get("email", "").strip().lower()
        if not auth.EMAIL_RE.fullmatch(email):
            flash("That does not look like an email address.")
        elif not people.add_org_judge(g.db, org, email, name=request.form.get("name", ""),
                                      expertise=request.form.get("expertise", ""), affiliation=request.form.get("affiliation", ""),
                                      phone=request.form.get("phone", ""), added_by=g.user["email"]):
            flash(f"{email} is already on your judge list.")
        return redirect(request.form.get("back") if request.form.get("back", "").startswith(f"/org/{slug}/") else f"/org/{slug}/judges")

    @app.get("/org/<slug>/people")
    @login_required
    def org_people(slug):
        org = my_org(slug, approved=True)
        members = g.db.all("SELECT u.name, u.email, m.role, m.created_at FROM org_members m JOIN users u ON u.id = m.user_id "
                           "WHERE m.org_id = ? ORDER BY m.created_at", (org["id"],))
        invites = g.db.all("SELECT * FROM org_invites WHERE org_id = ? ORDER BY created_at", (org["id"],))
        return render_template("org/people.html", org=org, members=members, invites=invites, tab="people")

    @app.post("/org/<slug>/people")
    @login_required
    def org_invite(slug):
        org = my_org(slug, approved=True)
        email = request.form.get("email", "").strip().lower()
        if not auth.EMAIL_RE.fullmatch(email):
            flash("That does not look like an email address.")
        else:
            result = people.invite_co_organizer(g.db, org, email, g.user)
            flash(f"{email} is now an organizer." if result == "member" else f"{email} will join as an organizer when they sign in.")
        return redirect(f"/org/{slug}/people")

    # ------------------------------------------------------------ the hackathon setup
    @app.get("/org/<slug>/e/<event_slug>")
    @login_required
    def org_event(slug, event_slug):
        my_event(slug, event_slug)                       # check it is yours before sending you anywhere
        return redirect(f"/org/{slug}/e/{event_slug}/setup")

    @app.post("/org/<slug>/e/<event_slug>/open-join")
    @login_required
    def org_open_join(slug, event_slug):
        """Whether every student who signs in to Arbiter gets this hackathon's join code by email (on by default)."""
        org, event = my_event(slug, event_slug)
        settings = json.loads(event.get("settings") or "{}")
        settings["open_join"] = request.form.get("open_join") == "1"
        g.db.update("events", {"id": event["id"]}, {"settings": json.dumps(settings), "updated_at": now()})
        flash("Every student who signs in now gets the join code by email." if settings["open_join"]
              else "Only students you share the code with can join.")
        page = "teams" if request.form.get("back") == "teams" else "setup"
        return redirect(f"/org/{slug}/e/{event_slug}/{page}#share")

    @app.get("/org/<slug>/e/<event_slug>/setup")
    @app.get("/org/<slug>/e/<event_slug>/setup/<section>")
    @login_required
    def setup_page(slug, event_slug, section=""):
        org, event = my_event(slug, event_slug)
        if section and section not in ev.SECTION_KEYS:
            abort(404)
        setup = ev.load(g.db, event)
        missing = ev.completeness(setup)
        extra = {}
        if section == "judges":
            extra["pool"] = g.db.all("SELECT * FROM org_judges WHERE org_id = ? ORDER BY name, email", (org["id"],))
        if section == "judging":
            teams = int(event["expected_teams_max"] or event["expected_teams_min"] or 50)
            extra.update(deep_default=quote.shortlist_size(setup, teams), deep_now=quote.deep_count(setup, teams), teams=teams,
                         top_k=quote.top_picks(setup), deep_cost=quote.COSTS["deep_typical"])
        if section == "review":
            extra["est"] = quote.estimate(setup)
            extra["quote"] = g.db.one("SELECT * FROM quotes WHERE event_id = ? AND status IN ('sent', 'accepted') "
                                      "ORDER BY created_at DESC", (event["id"],))
        return render_template(f"setup/{section or 'overview'}.html", org=org, event=event, s=setup, missing=missing,
                               section=section or "overview", sections=ev.SECTIONS, ev=ev, locked=event["status"] in LOCKED, **extra)

    @app.post("/org/<slug>/e/<event_slug>/setup/<section>")
    @login_required
    def setup_save(slug, event_slug, section):
        org, event = my_event(slug, event_slug)
        if section not in ev.SECTION_KEYS:
            abort(404)
        if event["status"] in LOCKED and section not in ("judges",):
            abort(403, "The hackathon has started; its setup can no longer change.")
        f, do = request.form, request.form.get("do", "save")
        eid = event["id"]

        if section == "basics":
            name = f.get("name", "").strip()
            if len(name) < 3:
                flash("Please give the hackathon a name.")
                return back_to(org, event, section)
            g.db.update("events", {"id": eid}, {"name": name[:120], "tagline": f.get("tagline", "").strip()[:160],
                                                "description": f.get("description", "").strip()[:6000], "updated_at": now()})
            return back_to(org, event, "format")

        if section == "format":
            values = {"format": f.get("format") if f.get("format") in ev.FORMATS else "offline",
                      "venue": f.get("venue", "").strip()[:200],
                      "audience": f.get("audience") if f.get("audience") in ev.AUDIENCES else "college",
                      "project_kinds": json.dumps([k for k in f.getlist("kinds") if k in ev.PROJECT_KINDS]),
                      "starts_at": ev.to_iso_local(f.get("starts_at", "")), "ends_at": ev.to_iso_local(f.get("ends_at", "")),
                      "judging_at": ev.to_iso_local(f.get("judging_at", "")),
                      "reports_needed_by": ev.to_iso_local(f.get("reports_needed_by", "")),
                      "expected_teams_min": _form_int("teams_min", 0, 0, 5000),
                      "expected_teams_max": _form_int("teams_max", 0, 0, 5000),
                      "judges_count": _form_int("judges_count", 0, 0, 500), "pitch_minutes": _form_int("pitch_minutes", 0, 0, 120),
                      "updated_at": now()}
            if values["expected_teams_max"] and values["expected_teams_max"] < values["expected_teams_min"]:
                values["expected_teams_max"] = values["expected_teams_min"]
            price_fields = ("starts_at", "ends_at", "expected_teams_min", "expected_teams_max")
            if any(str(values[k]) != str(event.get(k)) for k in price_fields):
                needs_new_quote(event)
            g.db.update("events", {"id": eid}, values)
            phases = g.db.all("SELECT * FROM phases WHERE event_id = ?", (eid,))
            if len(phases) == 1 and not phases[0]["deadline"] and values["ends_at"]:
                g.db.update("phases", {"id": phases[0]["id"]}, {"deadline": values["ends_at"]})   # the final round ends with the event
            return back_to(org, event, "kind")

        if section == "kind":
            if do == "save":
                t = f.get("type") if f.get("type") in ev.TYPES else "open"
                g.db.update("events", {"id": eid}, {"hackathon_type": t, "updated_at": now()})
                settings = json.loads(event.get("settings") or "{}")
                if f.get("startup") == "1" and not settings.get("startup_style"):
                    ev.make_startup_style(g.db, {**event, "hackathon_type": t})
                return back_to(org, event, section)
            if do == "add_track":
                name = f.get("name", "").strip()
                if name:
                    pos = g.db.value("SELECT COUNT(*) AS n FROM tracks WHERE event_id = ?", (eid,), 0)
                    g.db.insert("tracks", {"id": new_id(), "event_id": eid, "name": name[:80], "description": f.get("description", "").strip()[:2000],
                                           "sponsor": f.get("sponsor", "").strip()[:120], "position": pos})
            elif do == "add_problem":
                title = f.get("title", "").strip()
                if title:
                    track = f.get("track_id", "")
                    if track and not ev.owned(g.db, "tracks", track, event):
                        track = ""
                    n = g.db.value("SELECT COUNT(*) AS n FROM problem_statements WHERE event_id = ?", (eid,), 0)
                    g.db.insert("problem_statements", {"id": new_id(), "event_id": eid, "track_id": track,
                                                       "code": f.get("code", "").strip()[:20] or f"PS-{n + 1}", "title": title[:200],
                                                       "description": f.get("description", "").strip()[:6000],
                                                       "expected_output": f.get("expected_output", "").strip()[:2000], "position": n})
            elif do in ("delete_track", "delete_problem"):
                ev.delete_row(g.db, "tracks" if do == "delete_track" else "problem_statements", f.get("id", ""), event)
            return back_to(org, event, section)

        if section == "rounds":
            if do == "add_phase":
                name = f.get("name", "").strip()
                if name:
                    ev.add_phase(g.db, event, name, deadline=ev.to_iso_local(f.get("deadline", "")),
                                 opens_at=ev.to_iso_local(f.get("opens_at", "")), late_allowed=1 if f.get("late") == "1" else 0)
            elif do == "save_phase":
                p = ev.owned(g.db, "phases", f.get("id", ""), event)
                if p:
                    g.db.update("phases", {"id": p["id"]}, {"name": f.get("name", p["name"]).strip()[:80] or p["name"],
                                                           "opens_at": ev.to_iso_local(f.get("opens_at", "")),
                                                           "deadline": ev.to_iso_local(f.get("deadline", "")),
                                                           "late_allowed": 1 if f.get("late") == "1" else 0,
                                                           "judged": 1 if f.get("judged", "1") == "1" else 0})
            elif do == "delete_phase":
                if g.db.value("SELECT COUNT(*) AS n FROM phases WHERE event_id = ?", (eid,), 0) <= 1:
                    flash("A hackathon needs at least one submission round.")
                else:
                    ev.delete_row(g.db, "phases", f.get("id", ""), event)
            return back_to(org, event, section)

        if section == "submit":
            try:
                if do == "add_field":
                    ev.add_field(g.db, event, f.get("phase_id", ""), label=f.get("label", "Question"), ftype=f.get("type", "short_text"),
                                 help_=f.get("help", ""), required=f.get("required") == "1", options=_lines(f.get("options", "")),
                                 ai_use=f.get("ai_use", "context"), max_len=_form_int("max_len", 0, 0, 20000))
                elif do == "save_field":
                    fld = ev.owned(g.db, "form_fields", f.get("id", ""), event)
                    if fld:
                        g.db.update("form_fields", {"id": fld["id"]}, {
                            "label": f.get("label", fld["label"]).strip()[:200] or fld["label"], "help": f.get("help", "").strip()[:300],
                            "required": 1 if f.get("required") == "1" else 0,
                            "ai_use": f.get("ai_use") if f.get("ai_use") in ev.AI_USES else fld["ai_use"],
                            "options": json.dumps(_lines(f.get("options", ""))[:40]) if fld["type"] in ("choice", "multi_choice", "chips", "metrics")
                            else fld["options"]})
                elif do in ("up", "down"):
                    ev.move_field(g.db, event, f.get("id", ""), 1 if do == "down" else -1)
                elif do == "delete_field":
                    ev.delete_row(g.db, "form_fields", f.get("id", ""), event)
            except ValueError as exc:
                flash(str(exc))
            return back_to(org, event, section)

        if section == "judging":
            if f.get("remove"):
                ev.delete_row(g.db, "criteria", f.get("remove", ""), event)
            elif do == "save_criteria":
                for c in g.db.all("SELECT * FROM criteria WHERE event_id = ?", (eid,)):
                    g.db.update("criteria", {"id": c["id"]}, {
                        "name": (f.get(f"name_{c['id']}", c["name"]).strip() or c["name"])[:80],
                        "description": f.get(f"desc_{c['id']}", c["description"]).strip()[:500],
                        "weight": _form_int(f"weight_{c['id']}", c["weight"], 0, 100)})
            elif do == "add_criterion":
                name = f.get("name", "").strip()
                if name:
                    pos = g.db.value("SELECT COUNT(*) AS n FROM criteria WHERE event_id = ?", (eid,), 0)
                    track = f.get("track_id", "") if ev.owned(g.db, "tracks", f.get("track_id", ""), event) else ""
                    g.db.insert("criteria", {"id": new_id(), "event_id": eid, "track_id": track, "name": name[:80],
                                             "description": f.get("description", "").strip()[:500],
                                             "weight": _form_int("weight", 10, 0, 100), "how_checked": "both", "position": pos})
            elif do == "delete_criterion":
                ev.delete_row(g.db, "criteria", f.get("id", ""), event)
            elif do == "add_prize":
                name = f.get("name", "").strip()
                if name:
                    pos = g.db.value("SELECT COUNT(*) AS n FROM prizes WHERE event_id = ?", (eid,), 0)
                    track = f.get("track_id", "") if ev.owned(g.db, "tracks", f.get("track_id", ""), event) else ""
                    g.db.insert("prizes", {"id": new_id(), "event_id": eid, "name": name[:80],
                                           "kind": f.get("kind") if f.get("kind") in ev.PRIZE_KINDS else "winner",
                                           "places": _form_int("places", 1, 1, 500), "track_id": track,
                                           "reward": f.get("reward", "").strip()[:200], "position": pos})
                    needs_new_quote(event)
            elif do == "delete_prize":
                if ev.delete_row(g.db, "prizes", f.get("id", ""), event):
                    needs_new_quote(event)
            elif do == "save_deep":
                n = _form_int("deep_reviews", 0, 0, 5000)                # 0 = the default from the prize levels
                if n != event["max_deep_reviews"]:
                    g.db.update("events", {"id": eid}, {"max_deep_reviews": n, "updated_at": now()})
                    needs_new_quote(event)
                flash(f"Deep reviews: the top {n} teams." if n else "Deep reviews: the default for your prize levels.")
            return back_to(org, event, section)

        if section == "rules":
            tmin, tmax = _form_int("team_min", 1, 1, 20), _form_int("team_max", 4, 1, 20)
            values = {"team_min": min(tmin, tmax), "team_max": max(tmin, tmax), "rules": f.get("rules", "").strip()[:8000],
                      "updated_at": now()}
            for key, (_label, options) in ev.POLICIES.items():
                if f.get(key) in options:
                    values[key] = f.get(key)
            g.db.update("events", {"id": eid}, values)
            return back_to(org, event, "judges")

        if section == "judges":
            email = f.get("email", "")
            if do == "assign":
                if not people.assign_judge(g.db, org, event, email, g.user):
                    flash("Add that judge to your organization's judge list first.")
            elif do == "unassign":
                people.unassign_judge(g.db, org, event, email, g.user["email"])
            return back_to(org, event, section)

        if section == "expect":
            g.db.update("events", {"id": eid}, {"winning_looks_like": f.get("winning", "").strip()[:4000],
                                                "wants": json.dumps([w for w in f.getlist("wants") if w in ev.WANTS]),
                                                "payer": "teams" if f.get("payer") == "teams" else "organizer", "updated_at": now()})
            return back_to(org, event, "review")

        if section == "review":
            setup = ev.load(g.db, event)
            if do == "request_quote":
                if ev.completeness(setup)["review"]:
                    flash("A few sections still need something before we can price it.")
                    return back_to(org, event, section)
                if event["status"] == "draft":
                    g.db.update("events", {"id": eid}, {"status": "quote_requested", "updated_at": now()})
                    est = quote.estimate(setup)
                    for founder in sorted(people.founder_emails()):
                        mail.send(g.db, founder, f"Quote needed: {event['name']} ({org['name']})",
                                  f"{org['name']} finished setting up {event['name']}: about {est['teams']} teams over {est['hours']} hours, "
                                  f"shortlist of {est['shortlist']}.\nTypical AI cost ₹{est['typical']:,}, worst case ₹{est['worst']:,}; "
                                  f"suggested ₹{est['per_team']} per team.\n\nPrice it: {mail.base_url()}/founders/quote/{eid}",
                                  kind="quote_requested", org_id=org["id"], event_id=eid)
                    g.db.audit("quote_requested", g.user["email"], org_id=org["id"], event_id=eid)
                    flash("Thank you. We'll send you a price, usually within a few hours.")
            elif do == "accept_quote":
                q = g.db.one("SELECT * FROM quotes WHERE event_id = ? AND status = 'sent' ORDER BY created_at DESC", (eid,))
                if not q or event["status"] != "quoted":
                    abort(400, "There is no quote to accept.")
                g.db.update("quotes", {"id": q["id"]}, {"status": "accepted"})
                g.db.update("events", {"id": eid}, {"status": "ready", "ai_budget_paise": q["worst_paise"], "updated_at": now()})
                g.db.audit("quote_accepted", g.user["email"], org_id=org["id"], event_id=eid, quote=q["id"])
                for founder in sorted(people.founder_emails()):
                    mail.send(g.db, founder, f"Quote accepted: {event['name']}", f"{org['name']} accepted the price for {event['name']}.",
                              kind="quote_accepted", org_id=org["id"], event_id=eid)
                flash("Accepted. Your hackathon is ready: share the join code with your teams.")
            return back_to(org, event, section)

        abort(400)
