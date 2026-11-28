"""The student journey: what each team has done, what comes next, its feedback, awards and certificates."""
from __future__ import annotations

import json

from . import engine, teams as tm
from .db import DB, now

AFTER = ("results", "closed")


def settings(event: dict) -> dict:
    try:
        return json.loads(event.get("settings") or "{}")
    except ValueError:
        return {}


def awards(db: DB, event: dict, team: dict) -> list[str]:
    return [a["label"] for a in db.all("SELECT label FROM awards WHERE event_id = ? AND team_id = ? ORDER BY created_at",
                                       (event["id"], team["id"]))]


def rounds(db: DB, event: dict, team: dict) -> list[dict]:
    phases = db.all("SELECT * FROM phases WHERE event_id = ? ORDER BY position", (event["id"],))
    subs = {s["phase_id"]: s for s in db.all("SELECT * FROM submissions WHERE team_id = ?", (team["id"],))}
    return [{**p, "state": tm.round_state(event, p), "sub": subs.get(p["id"])} for p in phases]


def journey(event: dict, team: dict, members: list, rnds: list, check: dict) -> dict:
    """Every step of the team's hackathon, in order, each done / to do / now / later, and the one to do next."""
    slug, st = event["slug"], event["status"]
    open_ = st in tm.OPEN_STATUSES
    steps = [{"key": "join", "title": "Join the hackathon", "text": f"You're registered for {event['name']}.", "state": "done"}]
    enough = len(members) >= int(event["team_min"] or 1)
    steps.append({"key": "team", "title": "Build your team",
                  "text": f"{len(members)} of up to {event['team_max']} people." + ("" if enough else f" You need at least {event['team_min']}."),
                  "state": "done" if enough else "todo", "url": f"/e/{slug}/team/members", "action": "Invite teammates"})
    if team.get("paid_status") == "unpaid":
        steps.append({"key": "fee", "title": "Pay your team's fee", "text": "One payment for the whole team.", "state": "todo",
                      "url": f"/e/{slug}/team#fee", "action": "Pay"})
    repo_ok = (check.get("repo") or {}).get("ok")
    has_project = bool(team.get("project_name") and team.get("repo_url"))
    text = "Name your project and add its GitHub repository and live link."
    if has_project:
        text = (check.get("repo") or {}).get("text") or "Your project and links are saved."
    steps.append({"key": "project", "title": "Add your project", "text": text,
                  "state": "done" if has_project and repo_ok is not False else "todo", "url": f"/e/{slug}/team/project",
                  "action": "Edit project" if has_project else "Add project", "warn": has_project and repo_ok is False})
    sent = sum(1 for r in rnds if r["sub"] and r["sub"]["status"] == "submitted")
    first_open = next((r for r in rnds if r["state"] in ("open", "late") and not (r["sub"] and r["sub"]["status"] == "submitted")), None)
    steps.append({"key": "submit", "title": "Submit before the deadline", "text": f"{sent} of {len(rnds)} round{'s' if len(rnds) != 1 else ''} submitted.",
                  "state": "done" if rnds and sent == len(rnds) else ("todo" if open_ else "later"),
                  "url": f"/e/{slug}/team/round/{first_open['id']}" if first_open else "", "action": "Submit"})
    steps.append({"key": "share", "title": "Share your project", "text": "Your project card with a QR code, and a public project page.",
                  "state": "optional" if team.get("project_name") else "later", "url": f"/e/{slug}/team/share", "action": "Get your card"})
    steps.append({"key": "judging", "title": "Judging", "text": {"judging": "Under way: Arbiter is reading every project, then the judges decide."}.get(
                      st, "Done." if st in AFTER else "Starts after the deadline. Your code is judged as it was at the deadline."),
                  "state": "now" if st == "judging" else ("done" if st in AFTER else "later")})
    steps.append({"key": "results", "title": "Results, feedback and certificates",
                  "text": "The results are out." if st in AFTER else "They appear here once the organizers publish the results.",
                  "state": "now" if st in AFTER else "later", "url": f"/e/{slug}/team/results", "action": "See your results"})
    nxt = next((s for s in steps if s["state"] == "todo"), None) or next((s for s in steps if s["state"] == "now"), None)
    if not nxt and open_ and team.get("project_name"):           # everything done before the deadline: say so, and offer sharing
        nxt = {"title": "You're all set", "text": "Everything is in. You can still change your project until the deadline. "
                                                 "Meanwhile, share your project card.", "url": f"/e/{slug}/team/share", "action": "Get your card"}
    for i, s in enumerate(steps, 1):
        s["n"] = i
    return {"steps": steps, "next": nxt, "sent": sent}


def feedback(db: DB, team: dict) -> dict:
    """What worked and what to improve, from Arbiter's explanation of the team (or its report)."""
    from . import reports, writer
    story = writer.story_of(db, team["id"])
    if story.get("strengths") or story.get("concerns"):
        return {"good": story.get("strengths") or [], "improve": story.get("concerns") or [], "line": story.get("one_line", "")}
    rep = engine.latest_report(db, team["id"])
    brief = reports.brief_of((rep or {}).get("data") or {})
    return {"good": brief.get("what_works") or [], "improve": brief.get("what_doesnt") or [], "line": ""}


def certificate_for(db: DB, event: dict, team: dict, user: dict) -> dict:
    """This member's certificate record (made the first time they ask for it)."""
    from . import cards
    row = db.one("SELECT * FROM certificates WHERE event_id = ? AND user_id = ?", (event["id"], user["id"]))
    award = ", ".join(awards(db, event, team))
    name = (user.get("name") or user["email"].split("@")[0]).strip()
    if row:
        if row["award"] != award or row["name"] != name:
            db.run("UPDATE certificates SET award = ?, name = ? WHERE code = ?", (award, name, row["code"]))
            row = {**row, "award": award, "name": name}
        return row
    code = cards.new_code()
    while db.one("SELECT 1 AS x FROM certificates WHERE code = ?", (code,)):
        code = cards.new_code()
    return db.insert("certificates", {"code": code, "event_id": event["id"], "team_id": team["id"], "user_id": user["id"],
                                      "name": name, "award": award, "created_at": now()})
