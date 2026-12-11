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
                  "text": "The results are out." if st in AFTER else "They appear here once the results are published.",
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
    fresh = {"code": code, "event_id": event["id"], "team_id": team["id"], "user_id": user["id"],
             "name": name, "award": award, "kind": kind, "created_at": now()}
    if db.insert_ignore("certificates", fresh):              # 11 Dec: two downloads at once make one certificate, not two
        return fresh
    return db.one("SELECT * FROM certificates WHERE event_id = ? AND user_id = ? AND kind = ?", (event["id"], user["id"], kind))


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


def certificate_file(db: DB, event: dict, code: str, kind: str, width: int = 0) -> tuple[bytes, str, str] | None:
    """One issued official certificate as a file, for organizers and judges (4 Dec): kind png (full size, or a small JPEG
    preview when `width` is given) or pdf. Returns (data, mimetype, filename) or None when there is no such certificate."""
    import io
    from . import cards
    row = db.one("SELECT * FROM certificates WHERE code = ? AND event_id = ? AND kind = 'official'", (code, event["id"]))
    if not row or kind not in ("png", "pdf"):
        return None
    team = db.one("SELECT * FROM teams WHERE id = ?", (row["team_id"],)) or {"name": "", "project_name": ""}
    im = draw_certificate(db, event, team, row)
    if kind == "pdf":
        return cards.pdf(im), "application/pdf", f"certificate-{code}.pdf"
    if width:
        im.thumbnail((max(200, min(1400, width)), 2000))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=84)        # a preview: JPEG is 10x smaller and far faster than PNG
        return buf.getvalue(), "image/jpeg", f"certificate-{code}.jpg"
    return cards.png(im), "image/png", f"certificate-{code}.png"


def certificate_teams(db: DB, event: dict) -> list[dict]:
    """4 Dec (boss): the published certificates, team by team, in the final ranking's order: each team's place, award and every
    member's certificate. One query for the certificates plus the ranking's own few (never one per team)."""
    from . import ranking
    by_team: dict[str, list[dict]] = {}
    for c in issued(db, event):
        by_team.setdefault(c["team_id"], []).append(c)
    out = []
    for r in ranking.order(db, event):
        certs = by_team.pop(r["team"]["id"], [])
        if certs:
            out.append({"team": r["team"], "place": r["rank"], "award": certs[0]["award"], "certs": certs})
    for certs in by_team.values():                 # a team withdrawn after the certificates were issued: still listed, last
        out.append({"team": {"id": certs[0]["team_id"], "name": certs[0]["team_name"], "project_name": certs[0]["project_name"],
                             "slug": certs[0].get("team_slug") or ""}, "place": None, "award": certs[0]["award"], "certs": certs})
    return out


def issued(db: DB, event: dict) -> list[dict]:
    """Every official certificate of a hackathon, for the organizer's list (old-format codes are renewed first)."""
    from . import cards
    for old in db.all("SELECT code FROM certificates WHERE event_id = ? AND LENGTH(code) != 18", (event["id"],)):
        db.run("UPDATE certificates SET code = ? WHERE code = ?", (cards.new_code(), old["code"]))
    return db.all("SELECT c.*, t.name AS team_name, t.slug AS team_slug, t.project_name, u.email FROM certificates c JOIN teams t ON t.id = c.team_id "
                  "JOIN users u ON u.id = c.user_id WHERE c.event_id = ? AND c.kind = 'official' ORDER BY c.award = '', t.name, c.name",
                  (event["id"],))


def publish(db: DB, event: dict, org: dict, by_email: str, role: str) -> tuple[int, int]:
    """Publishing is the judgment (4 Dec, boss): the order on screen becomes final, the leaderboard goes live, every project
    gets its permanent page and every participant is emailed their result once. Shared by the organizer's results page and the
    judges' room so both buttons do exactly the same. Certificates come after, as the last step (publish_certificates).
    Returns (0, participants emailed)."""
    if event["status"] in AFTER:
        return 0, 0
    from . import ranking
    # 11 Dec (audit BUG-019): compare-and-set. Only the one press that moves the status on does the rest; an organizer and two
    # judges pressing at once used to send every staff notice three times. (On PostgreSQL the UPDATE locks the row, so a
    # second press waits, then finds the status already changed and updates nothing.)
    won = db.run("UPDATE events SET status = 'results', updated_at = ? WHERE id = ? AND status NOT IN ('results', 'closed')",
                 (now(), event["id"]))
    if won.rowcount != 1:
        return 0, 0
    ranking.follow_judges(db, event, by_email, role)          # the published ranking is the judges' scores (ties: Arbiter's higher score)
    db.audit("results_published", by_email, org_id=org["id"], event_id=event["id"], role=role)
    event = db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
    made = 0                                                 # 4 Dec (boss): certificates are their own, last step (publish_certificates)
    sent = 0
    if not settings(event).get("results_emailed_at"):
        sent = email_results(db, event, org)
        conf = settings(event)
        conf["results_emailed_at"] = now()
        db.update("events", {"id": event["id"]}, {"settings": json.dumps(conf), "updated_at": now()})
    notify_published(db, event, org, made, sent)
    return made, sent


def notify_published(db: DB, event: dict, org: dict, made: int, emailed: int) -> None:
    """The organizers and judges are told the results are out and the participants emailed, and that the last step is to
    publish the certificates (from the organizers' certificates page or the judging room)."""
    from . import mail
    base = mail.base_url()
    told = (f"{emailed} participant{'s are' if emailed != 1 else ' is'} being emailed their result" if emailed
            else "participants had already been emailed")
    last = "Last step: publish every participant's certificate"
    for m in db.all("SELECT u.email FROM org_members m JOIN users u ON u.id = m.user_id WHERE m.org_id = ?", (org["id"],)):
        mail.send(db, m["email"], f"{event['name']}: results published",
                  f"The results of {event['name']} are published and {told}. The leaderboard is live: "
                  f"{base}/e/{event['slug']}/leaderboard\n\n{last} here:\n{base}/org/{org['slug']}/e/{event['slug']}/certificates",
                  kind="results_published", org_id=org["id"], event_id=event["id"],
                  dedupe=f"results_published:{event['id']}:{m['email']}")
    for j in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],)):
        mail.send(db, j["email"], f"{event['name']}: the results are published",
                  f"Thank you for judging {event['name']}. The results are published: {base}/e/{event['slug']}/leaderboard\n\n"
                  f"{last} from the judging room:\n{base}/judge/{event['slug']}#certificates",
                  kind="results_published", org_id=org["id"], event_id=event["id"],
                  dedupe=f"results_published:{event['id']}:{j['email']}")


TEMPLATE_MAX = 8 * 1024 * 1024


def save_template(db: DB, event: dict, data: bytes) -> str:
    """The organizer's certificate design (PNG/JPG/WebP). Re-drawn by us so nothing but pixels is kept. Returns a problem to
    show, or "" when saved. Shared by the organizers' certificates page and the judging room."""
    import io
    from PIL import Image
    from . import files
    if not data:
        return "Choose your certificate design first (PNG or JPG)."
    if len(data) > TEMPLATE_MAX:
        return "The design can be at most 8 MB."
    try:
        im = Image.open(io.BytesIO(data))
        im.verify()
        im = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return "That file isn't an image we can read. Upload a PNG or JPG."
    if im.width < 800 or im.width > 8000 or im.height > 8000:
        return "Use an image between 800 and 8,000 pixels wide (A4 at 150-300 dpi is ideal)."
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    key = f"{event['id']}/certificate-template.png"
    files.put(db, key, buf.getvalue(), "image/png")
    conf = settings(event)
    cert = dict(conf.get("cert") or {})
    from .certdesign import PER_DESIGN
    for k in PER_DESIGN:                                  # 4 Dec: boxes and spots belong to the old design, not this one
        cert.pop(k, None)
    cert.update(template_key=key, name_x=cert.get("name_x", 50), name_y=cert.get("name_y", 50), name_size=cert.get("name_size", 5),
                uploaded_at=now())
    conf["cert"] = cert
    db.update("events", {"id": event["id"]}, {"settings": json.dumps(conf), "updated_at": now()})
    event["settings"] = json.dumps(conf)
    return ""


def final_samples(db: DB, event: dict, limit: int = 4) -> list[dict]:
    """4 Dec (boss): the final check before publishing: real people's certificates exactly as they will go out, one from each
    award (1st, 2nd...) and one participant without an award. Two queries."""
    won: dict[str, str] = {}
    for a in db.all("SELECT team_id, label FROM awards WHERE event_id = ? ORDER BY created_at", (event["id"],)):
        won[a["team_id"]] = (won[a["team_id"]] + ", " if a["team_id"] in won else "") + a["label"]
    out, seen_awards, plain = [], set(), None
    for p in participants(db, event):
        award = won.get(p["team_id"], "")
        if award and award not in seen_awards and len(out) < limit - 1:
            seen_awards.add(award)
            out.append({**p, "award": award})
        elif not award and plain is None:
            plain = {**p, "award": ""}
    return out + ([plain] if plain else [])


def preview_certificate(db: DB, event: dict, org: dict, user_id: str = ""):
    """A sample certificate on the uploaded design, with the name where the organizer placed it. With `user_id`: that real
    participant's certificate as it will be published (their name, team and award; the code is a placeholder until issued)."""
    from . import cards, files, mail
    conf = settings(event).get("cert") or {}
    template = files.get(db, conf.get("template_key")) if conf.get("template_key") else None
    who = next((p for p in final_samples(db, event, 50) if p["id"] == user_id), None) if user_id else None
    if who:
        name = (who.get("name") or who["email"].split("@")[0]).strip()
        team, project, award, code = who["team_name"], who.get("project_name") or "", who["award"], "ARB-PREV-IEW0-0000"
    else:
        name, team, project, award, code = "Asha Rao", "Team Lumen", "FarmAssist", "Winner · 1st place", "ARB-SAMP-LE00"
    im = cards.certificate(name=name, team=team, project=project, event_name=event["name"], org_name=org["name"],
                           date_text="the last day of your hackathon", award=award, code=code,
                           verify_url=f"{mail.base_url()}/c/{code}", template=template, layout=conf)
    im.thumbnail((1400, 1400))
    return im


def certs_out(event: dict) -> bool:
    """Official certificates exist for participants only once someone pressed Publish certificates (4 Dec, boss)."""
    return event["status"] in AFTER and bool((settings(event).get("cert") or {}).get("published_at"))


def own_certificates(event: dict) -> bool:
    """4 Dec (boss): the organizers give official certificates themselves (their own website or setup). Arbiter then makes no
    official certificates; participants get only Arbiter's complimentary one, clearly marked as not official."""
    return bool((settings(event).get("cert") or {}).get("own"))


def set_own_certificates(db: DB, event: dict, on: bool, by_email: str, role: str) -> None:
    if event["status"] == "closed":
        raise ValueError("The hackathon is over, so this can no longer change.")
    conf = settings(event)
    cert = dict(conf.get("cert") or {})
    cert["own"] = bool(on)
    conf["cert"] = cert
    db.update("events", {"id": event["id"]}, {"settings": json.dumps(conf), "updated_at": now()})
    event["settings"] = json.dumps(conf)
    db.audit("certificates_own_" + ("on" if on else "off"), by_email, org_id=event["org_id"], event_id=event["id"], role=role)


def finish_without_certificates(db: DB, event: dict, org: dict, by_email: str, role: str) -> None:
    """The last step when the organizers give their own certificates (4 Dec, boss): the results are already out, so the
    hackathon simply closes. No official certificates are made; organizers and judges are told it is over."""
    from . import mail
    if event["status"] != "results":
        raise ValueError("Publish the results first." if event["status"] not in AFTER else "The hackathon is already over.")
    if not own_certificates(event):
        raise ValueError("Turn on “We give our own certificates” first, or publish Arbiter's certificates.")
    conf = settings(event)
    conf["cert"] = {**(conf.get("cert") or {}), "finished_at": now(), "finished_by": by_email}
    won = db.run("UPDATE events SET settings = ?, status = 'closed', updated_at = ? WHERE id = ? AND status = 'results'",
                 (json.dumps(conf), now(), event["id"]))
    if won.rowcount != 1:                                     # 11 Dec: someone else finished it a moment ago
        raise ValueError("The hackathon is already over.")
    db.audit("hackathon_finished", by_email, org_id=org["id"], event_id=event["id"], role=role)
    base = mail.base_url()
    msg = (f"{event['name']} is over. The results are published and every participant can see theirs. You give the official "
           "certificates yourselves, so Arbiter made none; participants can download Arbiter's complimentary certificate, "
           "clearly marked as not the official one.")
    tell = {m["email"] for m in db.all("SELECT u.email FROM org_members m JOIN users u ON u.id = m.user_id WHERE m.org_id = ?", (org["id"],))}
    tell |= {j["email"] for j in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],))}
    for email in sorted(tell):
        mail.send(db, email, f"{event['name']} is over", f"{msg}\n\nThe final leaderboard: {base}/e/{event['slug']}/leaderboard",
                  kind="hackathon_finished", org_id=org["id"], event_id=event["id"], dedupe=f"hackathon_finished:{event['id']}:{email}")


def publish_certificates(db: DB, event: dict, org: dict, by_email: str, role: str) -> tuple[int, int]:
    """The last step (4 Dec, boss): after the results, an organizer or a judge publishes every participant's official
    certificate on the uploaded design. Each gets a code + QR anyone can verify at /verify, each participant is emailed theirs,
    organizers and judges are told, and the hackathon is over (status closed). Returns (certificates made, participants emailed).
    Raises ValueError with a message to show when it can't be done yet."""
    from . import mail
    if event["status"] not in AFTER:
        raise ValueError("Publish the results first. Certificates are the last step.")
    conf = settings(event)
    cert = dict(conf.get("cert") or {})
    if not cert.get("template_key"):
        raise ValueError("Upload your certificate design first, then press Publish certificates.")
    if cert.get("published_at"):
        raise ValueError("The certificates are already published.")
    if cert.get("own"):
        raise ValueError("You chose to give your own certificates. Turn that off first to publish Arbiter's.")
    if not participants(db, event):               # 4 Dec (boss): teams added by their repo link have no members yet
        raise ValueError("No participant has joined a team yet, so there is no one to make a certificate for. Teams added by "
                         "their repo link get certificates once their members join with the team code.")
    cert.update(enabled=True, published_at=now(), published_by=by_email)
    conf["cert"] = cert
    # 11 Dec (audit BUG-003): compare-and-set, then a few batched writes; the emails are rows sent after the commit, so the
    # page answers in a second and a timeout can never leave "emailed" participants without a certificate
    won = db.run("UPDATE events SET settings = ?, status = 'closed', updated_at = ? WHERE id = ? AND status = 'results'",
                 (json.dumps(conf), now(), event["id"]))
    if won.rowcount != 1:
        raise ValueError("The certificates are already published.")
    event = db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
    made = create_all_certificates(db, event)
    base = mail.base_url()
    issued_to = {r["user_id"]: r for r in db.all("SELECT * FROM certificates WHERE event_id = ? AND kind = 'official'", (event["id"],))}
    letters = []
    for p in participants(db, event):
        row = issued_to.get(p["id"])
        if not row:
            continue
        first = (p["name"] or "").split(" ")[0]
        letters.append({"to": p["email"], "subject": f"Your certificate from {event['name']}",
                        "body": "\n".join([f"Hello {first}," if first else "Hello,", "",
                                           f"Your official certificate from {org['name']} for {event['name']} is ready"
                                           + (f", with your award: {row['award']}." if row["award"] else "."), "",
                                           "Download it (PDF or image) from your Results page:", f"{base}/e/{event['slug']}/team/results", "",
                                           f"Its code is {row['code']}. Anyone can check it is genuine at {base}/c/{row['code']}",
                                           f"or at {base}/verify, by typing the code or with a photo of its QR code.", "",
                                           "Thank you for taking part.", f"{org['name']}, with Arbiter"]),
                        "kind": "certificate", "org_id": org["id"], "event_id": event["id"],
                        "dedupe": f"certificate:{event['id']}:{p['id']}"})
    sent = mail.send_many(db, letters)
    db.audit("certificates_published", by_email, org_id=org["id"], event_id=event["id"], role=role, made=made, emailed=sent)
    done = (f"{made} official certificate{'s' if made != 1 else ''} issued, and {sent} participant{'s are' if sent != 1 else ' is'} "
            f"being emailed their certificate. The hackathon is over.")
    for m in db.all("SELECT u.email FROM org_members m JOIN users u ON u.id = m.user_id WHERE m.org_id = ?", (org["id"],)):
        mail.send(db, m["email"], f"{event['name']}: certificates published, the hackathon is over",
                  f"{done}\n\nSee and open every certificate (PDF or image), and its code, here:\n"
                  f"{base}/org/{org['slug']}/e/{event['slug']}/certificates\n\n"
                  f"Anyone can check a certificate is genuine at {base}/verify, by typing its code or with a photo of its QR code.",
                  kind="certificates_published", org_id=org["id"], event_id=event["id"],
                  dedupe=f"certificates_published:{event['id']}:{m['email']}")
    for j in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],)):
        mail.send(db, j["email"], f"{event['name']}: certificates published, the hackathon is over",
                  f"{done}\n\nThank you for judging. The final leaderboard: {base}/e/{event['slug']}/leaderboard",
                  kind="certificates_published", org_id=org["id"], event_id=event["id"],
                  dedupe=f"certificates_published:{event['id']}:{j['email']}")
    return made, sent


def create_all_certificates(db: DB, event: dict) -> int:
    """One official certificate per PERSON (4 Dec, boss): every member of a team gets their own, in their own name, with the
    team's award ("2nd place" for each of the three members of the 2nd-place team) and their own code. Three queries for the
    whole hackathon plus one insert per new certificate (it was four queries per person: 2,400 for 600 people)."""
    from . import cards
    people = participants(db, event)
    won: dict[str, list[str]] = {}
    for a in db.all("SELECT team_id, label FROM awards WHERE event_id = ? ORDER BY created_at", (event["id"],)):
        won.setdefault(a["team_id"], []).append(a["label"])
    have = {r["user_id"]: r for r in db.all("SELECT * FROM certificates WHERE event_id = ? AND kind = 'official'", (event["id"],))}
    codes = {r["code"] for r in have.values()}
    made, fresh = 0, []
    for p in people:
        award = ", ".join(won.get(p["team_id"], []))
        name = (p.get("name") or p["email"].split("@")[0]).strip()
        row = have.get(p["id"])
        if row:
            if row["award"] != award or row["name"] != name or len(row["code"]) != 18:
                certificate_for(db, event, {"id": p["team_id"]}, p)     # the rare change: the one-person path fixes it
            continue
        code = cards.new_code()
        while code in codes:
            code = cards.new_code()
        codes.add(code)
        have[p["id"]] = {"code": code, "event_id": event["id"], "team_id": p["team_id"], "user_id": p["id"],
                         "name": name, "award": award, "kind": "official", "created_at": now()}
        fresh.append(have[p["id"]])
        made += 1
    db.insert_many("certificates", fresh, conflict="ON CONFLICT DO NOTHING")   # 11 Dec (audit BUG-003): one batch
    return made


def email_results(db: DB, event: dict, org: dict) -> int:
    """One email to every participant: the results are out, their award if any, and where to find feedback and certificates.
    11 Dec (audit BUG-002/010/011): two queries for everyone (it was one per person, sent while the organizer waited), one
    batch of outbox rows sent after the commit, each participant at most once ever. Returns how many were queued now."""
    from . import mail
    conf = settings(event)
    base = mail.base_url()
    won: dict[str, list[str]] = {}
    for a in db.all("SELECT team_id, label FROM awards WHERE event_id = ? ORDER BY created_at", (event["id"],)):
        won.setdefault(a["team_id"], []).append(a["label"])
    official = (conf.get("cert") or {}).get("published_at")
    link = f"{base}/e/{event['slug']}/team/results"
    letters = []
    for p in participants(db, event):
        got = won.get(p["team_id"], [])
        first = (p["name"] or "").split(" ")[0]
        lines = [f"Hello {first}," if first else "Hello,", "",
                 f"The results of {event['name']} have been announced.", ""]
        if got:
            lines += [f"Congratulations! {p['team_name']} won: {', '.join(got)}.", ""]
        lines += ["Please check them out here:", link, "",
                  "On that page you can:",
                  "  - see the final leaderboard and where your team placed",
                  *(["  - read the judges' feedback on your project"] if (conf.get("feedback") or {}).get("enabled") else []),
                  *([f"  - download your certificate from {org['name']} (PDF or image)"] if official else
                    [f"  - your certificate from {org['name']} follows in a separate email"]),
                  "  - download your certificate of participation from Arbiter by TechGates", "",
                  f"Share your project: {base}/e/{event['slug']}/team/share", "",
                  "Thank you for taking part.", f"{org['name']}, with Arbiter"]
        letters.append({"to": p["email"], "subject": f"The results of {event['name']} are out", "body": "\n".join(lines),
                        "kind": "results", "org_id": event["org_id"], "event_id": event["id"],
                        "dedupe": f"results:{event['id']}:{p['id']}"})
    return mail.send_many(db, letters)
