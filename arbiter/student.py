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


def certificate_for(db: DB, event: dict, team: dict, user: dict, kind: str = "official") -> dict:
    """This member's certificate record (made the first time it is needed). kind: official (the organizer's) or complimentary
    (Arbiter's own congratulations, never the official one)."""
    from . import cards
    row = db.one("SELECT * FROM certificates WHERE event_id = ? AND user_id = ? AND kind = ?", (event["id"], user["id"], kind))
    award = ", ".join(awards(db, event, team))
    name = (user.get("name") or user["email"].split("@")[0]).strip()
    if row and len(row["code"]) != 18:                       # 1 Dec: an old 8-character (guessable) code gets a new one
        fresh = cards.new_code()
        db.run("UPDATE certificates SET code = ? WHERE code = ?", (fresh, row["code"]))
        row = {**row, "code": fresh}
    if row:
        if row["award"] != award or row["name"] != name:
            db.run("UPDATE certificates SET award = ?, name = ? WHERE code = ?", (award, name, row["code"]))
            row = {**row, "award": award, "name": name}
        return row
    code = cards.new_code()
    while db.one("SELECT 1 AS x FROM certificates WHERE code = ?", (code,)):
        code = cards.new_code()
    return db.insert("certificates", {"code": code, "event_id": event["id"], "team_id": team["id"], "user_id": user["id"],
                                      "name": name, "award": award, "kind": kind, "created_at": now()})


def participants(db: DB, event: dict) -> list[dict]:
    """Every member of every active team in the hackathon, with their team."""
    return db.all("SELECT u.id, u.name, u.email, t.id AS team_id, t.name AS team_name, t.slug AS team_slug, t.project_name "
                  "FROM team_members m JOIN users u ON u.id = m.user_id JOIN teams t ON t.id = m.team_id "
                  "WHERE t.event_id = ? AND t.status = 'active' ORDER BY t.name, m.joined_at", (event["id"],))


def draw_certificate(db: DB, event: dict, team: dict, row: dict, complimentary: bool = False):
    """The certificate image for one issued record: the same drawing for the participant's download and the organizer's view."""
    from datetime import datetime
    from . import cards, files, mail
    conf = settings(event).get("cert") or {}
    org = db.one("SELECT name FROM organizations WHERE id = ?", (event["org_id"],))
    template = files.get(db, conf.get("template_key")) if conf.get("template_key") and not complimentary else None
    try:
        d = datetime.strptime((event.get("ends_at") or "")[:10], "%Y-%m-%d")
        date_text = f"{d.day} {d:%B %Y}"
    except ValueError:
        date_text = (event.get("ends_at") or "")[:10]
    return cards.certificate(name=row["name"], team=team["name"], project=team.get("project_name") or "", event_name=event["name"],
                             org_name=(org or {}).get("name", ""), date_text=date_text, award=row["award"], code=row["code"],
                             verify_url=f"{mail.base_url()}/c/{row['code']}", template=template, layout=conf,
                             complimentary=complimentary)


def issued(db: DB, event: dict) -> list[dict]:
    """Every official certificate of a hackathon, for the organizer's list (old-format codes are renewed first)."""
    from . import cards
    for old in db.all("SELECT code FROM certificates WHERE event_id = ? AND LENGTH(code) != 18", (event["id"],)):
        db.run("UPDATE certificates SET code = ? WHERE code = ?", (cards.new_code(), old["code"]))
    return db.all("SELECT c.*, t.name AS team_name, t.project_name, u.email FROM certificates c JOIN teams t ON t.id = c.team_id "
                  "JOIN users u ON u.id = c.user_id WHERE c.event_id = ? AND c.kind = 'official' ORDER BY c.award = '', t.name, c.name",
                  (event["id"],))


def notify_published(db: DB, event: dict, org: dict, made: int, emailed: int) -> None:
    """1 Dec (boss): the organizers and judges are told the results are out, the certificates issued and the participants
    emailed, with where to see them."""
    from . import mail
    base = mail.base_url()
    certs = db.value("SELECT COUNT(*) AS n FROM certificates WHERE event_id = ? AND kind = 'official'", (event["id"],), 0)
    line = (f"{certs} official certificate{'s' if certs != 1 else ''} issued" if certs else "Certificates are off for this hackathon")
    told = (f"every participant ({emailed}) has been emailed their result" if emailed else "participants had already been emailed")
    for m in db.all("SELECT u.email FROM org_members m JOIN users u ON u.id = m.user_id WHERE m.org_id = ?", (org["id"],)):
        mail.send(db, m["email"], f"{event['name']}: results published, certificates sent",
                  f"The results of {event['name']} are published. {line}; {told}.\n\n"
                  f"See and open every certificate (PDF or image), and its code, here:\n{base}/org/{org['slug']}/e/{event['slug']}/certificates\n\n"
                  f"Anyone can check a certificate is genuine at {base}/verify, by typing its code or with a photo of its QR code.",
                  kind="results_published", org_id=org["id"], event_id=event["id"])
    for j in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],)):
        mail.send(db, j["email"], f"{event['name']}: the results are published",
                  f"Thank you for judging {event['name']}. The organizers have published the results: {base}/{event['slug']}/leaderboard",
                  kind="results_published", org_id=org["id"], event_id=event["id"])


def create_all_certificates(db: DB, event: dict) -> int:
    made = 0
    for p in participants(db, event):
        team = db.one("SELECT * FROM teams WHERE id = ?", (p["team_id"],))
        before = db.one("SELECT 1 AS x FROM certificates WHERE event_id = ? AND user_id = ? AND kind = 'official'", (event["id"], p["id"]))
        certificate_for(db, event, team, p)
        made += 0 if before else 1
    return made


def email_results(db: DB, event: dict, org: dict) -> int:
    """One email to every participant: the results are out, their award if any, and where to find feedback and certificates."""
    from . import mail
    conf = settings(event)
    base = mail.base_url()
    sent = 0
    for p in participants(db, event):
        team = db.one("SELECT * FROM teams WHERE id = ?", (p["team_id"],))
        got = awards(db, event, team)
        first = (p["name"] or "").split(" ")[0]
        official = (conf.get("cert") or {}).get("enabled")
        link = f"{base}/e/{event['slug']}/team/results"
        lines = [f"Hello {first}," if first else "Hello,", "",
                 f"The results of {event['name']} have been announced.", ""]
        if got:
            lines += [f"Congratulations! {team['name']} won: {', '.join(got)}.", ""]
        lines += ["Please check them out here:", link, "",
                  "On that page you can:",
                  "  - see the final leaderboard and where your team placed",
                  *(["  - read the judges' feedback on your project"] if (conf.get("feedback") or {}).get("enabled") else []),
                  *([f"  - download your certificate from {org['name']} (PDF or image)"] if official else []),
                  "  - download your certificate of participation from Arbiter by TechGates", "",
                  f"Share your project: {base}/e/{event['slug']}/team/share", "",
                  "Thank you for taking part.", f"{org['name']}, with Arbiter"]
        mail.send(db, p["email"], f"The results of {event['name']} are out", "\n".join(lines), kind="results", org_id=event["org_id"], event_id=event["id"])
        sent += 1
    return sent

