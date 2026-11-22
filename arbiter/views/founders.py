"""The founders' console: every organization, quotes to price, spending, and the email outbox."""
from __future__ import annotations

import json

from flask import abort, flash, g, redirect, render_template, request

from .. import events as ev, mail, people, quote
from ..auth import founders_only
from ..db import new_id, now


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
                  "spent": g.db.value("SELECT COALESCE(SUM(cost_paise), 0) AS n FROM agent_runs", default=0)}
        return render_template("founders.html", orgs=orgs, totals=totals, waiting=waiting)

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
        event = g.db.one("SELECT e.*, o.name AS org_name, o.slug AS org_slug FROM events e JOIN organizations o ON o.id = e.org_id "
                         "WHERE e.id = ?", (event_id,))
        if not event:
            abort(404)
        setup = ev.load(g.db, event)
        est = quote.estimate(setup)
        last = g.db.one("SELECT * FROM quotes WHERE event_id = ? ORDER BY created_at DESC", (event_id,))
        return render_template("founders/quote.html", event=event, setup=setup, est=est, last=last,
                               types=ev.TYPES, wants=ev.WANTS)

    @app.post("/founders/quote/<event_id>")
    @founders_only
    def founders_send_quote(event_id):
        event = g.db.one("SELECT e.*, o.name AS org_name, o.slug AS org_slug, o.contact_email FROM events e "
                         "JOIN organizations o ON o.id = e.org_id WHERE e.id = ?", (event_id,))
        if not event:
            abort(404)
        est = quote.estimate(ev.load(g.db, event))
        try:
            per_team = int(request.form.get("per_team", est["per_team"]))
            min_fee = int(request.form.get("min_fee", est["min_fee"]))
            deep = int(request.form.get("deep", est["shortlist"]))
        except ValueError:
            abort(400, "Prices must be whole rupees.")
        if per_team < 0 or min_fee < 0 or deep < 1:
            abort(400, "Prices can't be negative and there must be at least one deep review.")
        g.db.run("UPDATE quotes SET status = 'superseded' WHERE event_id = ? AND status IN ('draft', 'sent')", (event_id,))
        g.db.insert("quotes", {"id": new_id(), "event_id": event_id, "typical_paise": est["typical"] * 100,
                               "worst_paise": est["worst"] * 100, "suggested_per_team_paise": est["per_team"] * 100,
                               "final_per_team_paise": per_team * 100, "min_fee_paise": min_fee * 100, "shortlist_size": deep,
                               "detail": json.dumps({"est": est, "note": request.form.get("note", "")[:1000]}),
                               "status": "sent", "created_at": now(), "decided_by": g.user["email"]})
        g.db.update("events", {"id": event_id}, {"status": "quoted", "price_per_team_paise": per_team * 100,
                                                 "min_fee_paise": min_fee * 100, "max_deep_reviews": deep, "updated_at": now()})
        total = max(per_team * est["teams"], min_fee)
        mail.send(g.db, event["contact_email"], f"Your price for {event['name']}",
                  f"Arbiter for {event['name']}: ₹{per_team} per team (minimum ₹{min_fee}), about ₹{total:,} for "
                  f"{est['teams']} teams. Deep reviews for up to {deep} shortlisted teams are included.\n\n"
                  f"{request.form.get('note', '').strip()}\n\nAccept it here: {mail.base_url()}/org/{event['org_slug']}/e/{event['slug']}/setup/review",
                  kind="quote_sent", org_id=event["org_id"], event_id=event_id)
        g.db.audit("quote_sent", g.user["email"], org_id=event["org_id"], event_id=event_id, per_team=per_team, min_fee=min_fee, deep=deep)
        flash(f"Quote sent to {event['org_name']}.")
        return redirect("/founders")

    @app.get("/founders/outbox")
    @founders_only
    def founders_outbox():
        mails = g.db.all("SELECT * FROM outbox ORDER BY created_at DESC LIMIT 200")
        return render_template("founders/outbox.html", mails=mails)
