"""Users, organizations and roles.

One Google account can hold several roles at once: a founder (fixed email list), an organizer (member of an approved
organization), a judge (invited by email to an event) and a student (member of a team). Everything an organizer, judge or
student may see is reached through these memberships, so one organization never sees another's data."""
from __future__ import annotations

import re

import os
from dataclasses import dataclass, field

from .db import DB, new_id, now, short_code, slugify


def founder_emails() -> set[str]:
    raw = os.getenv("FOUNDER_EMAILS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def is_founder(email: str) -> bool:
    return (email or "").strip().lower() in founder_emails()


# ---------------------------------------------------------------- users
def get_user(db: DB, user_id: str) -> dict | None:
    return db.one("SELECT * FROM users WHERE id = ?", (user_id,))


def sign_in(db: DB, email: str, name: str = "", google_sub: str = "", photo_url: str = "") -> dict:
    """Find or create the user for a verified email, record the sign-in, and link any judge invitations sent to that email."""
    email = email.strip().lower()
    user = db.one("SELECT * FROM users WHERE email = ?", (email,))
    if user is None:
        user = db.insert("users", {"id": new_id(), "email": email, "google_sub": google_sub or None, "name": name.strip()[:120],
                                   "photo_url": photo_url[:500], "phone": "", "created_at": now(), "last_login_at": now()})
    else:
        values = {"last_login_at": now()}
        if google_sub and not user.get("google_sub"):
            values["google_sub"] = google_sub
        if name and not user.get("name"):
            values["name"] = name.strip()[:120]
        if photo_url:
            values["photo_url"] = photo_url[:500]
        db.update("users", {"id": user["id"]}, values)
        user = {**user, **values}
    db.run("UPDATE event_judges SET user_id = ? WHERE lower(email) = ? AND user_id = ''", (user["id"], email))
    for inv in db.all("SELECT * FROM org_invites WHERE email = ?", (email,)):           # co-organizer invitations
        if not db.one("SELECT 1 AS x FROM org_members WHERE org_id = ? AND user_id = ?", (inv["org_id"], user["id"])):
            db.insert("org_members", {"org_id": inv["org_id"], "user_id": user["id"], "role": inv["role"],
                                      "added_by": inv["invited_by"], "created_at": now()})
        db.run("DELETE FROM org_invites WHERE org_id = ? AND email = ?", (inv["org_id"], email))
    send_join_codes(db, user)
    return user


def is_student(db: DB, user: dict) -> bool:
    """Everyone who is not a founder, an organizer or a judge (on any organization's judge list or any hackathon)."""
    email = user["email"].lower()
    return not (is_founder(email)
                or db.one("SELECT 1 AS x FROM org_members WHERE user_id = ?", (user["id"],))
                or db.one("SELECT 1 AS x FROM org_judges WHERE lower(email) = ?", (email,))
                or db.one("SELECT 1 AS x FROM event_judges WHERE lower(email) = ?", (email,)))


def open_hackathons(db: DB, user: dict) -> list[dict]:
    """Hackathons open for teams right now whose organizers let anyone who signs in see the code, minus ones the person
    is already in."""
    rows = db.all("SELECT e.*, o.name AS org_name FROM events e JOIN organizations o ON o.id = e.org_id "
                  "WHERE o.status = 'approved' AND e.status IN ('ready', 'live') ORDER BY e.starts_at, e.created_at")
    mine = {r["event_id"] for r in db.all("SELECT t.event_id FROM team_members m JOIN teams t ON t.id = m.team_id "
                                          "WHERE m.user_id = ?", (user["id"],))}
    import json as _json
    return [e for e in rows if e["id"] not in mine and _json.loads(e.get("settings") or "{}").get("open_join", True)]


def send_join_codes(db: DB, user: dict) -> int:
    """When a student signs in, email them the join code of every open hackathon they haven't been sent yet."""
    if not is_student(db, user):
        return 0
    from . import clock, mail
    sent = 0
    for e in open_hackathons(db, user):
        if db.one("SELECT 1 AS x FROM outbox WHERE kind = 'join_code' AND event_id = ? AND to_email = ?", (e["id"], user["email"].lower())):
            continue
        hello = f"Hello {user['name'].split(' ')[0]}," if user.get("name") else "Hello,"
        lines = [hello, "", f"{e['name']}, organized by {e['org_name']}, is open for teams on Arbiter.", "",
                 f"Your join code: {e['join_code']}", "", f"Join here: {mail.base_url()}/e/{e['slug']}",
                 f"Sign in with this email ({user['email']}), then create your team or join your friends' team."]
        if e["starts_at"] and e["ends_at"]:
            lines += ["", f"The hackathon runs {clock.pretty(e['starts_at'])} to {clock.pretty(e['ends_at'])}."]
        body = chr(10).join(lines)
        mail.send(db, user["email"], f"Your join code for {e['name']}: {e['join_code']}", body,
                  kind="join_code", org_id=e["org_id"], event_id=e["id"])
        sent += 1
    return sent


# ---------------------------------------------------------------- organizations
def parse_judges(text: str) -> list[dict]:
    """'Name, email, expertise' per line (only the email is required, in any position). Bad lines are skipped."""
    found, seen = [], set()
    for line in (text or "").splitlines()[:200]:
        parts = [p.strip() for p in re.split(r"[,;\t]", line) if p.strip()]
        email = next((p.lower() for p in parts if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", p)), "")
        if not email or email in seen:
            continue
        seen.add(email)
        rest = [p for p in parts if p.lower() != email]
        found.append({"email": email, "name": rest[0][:120] if rest else "", "expertise": ", ".join(rest[1:])[:200]})
    return found


def request_organization(db: DB, user: dict, *, name: str, kind: str, website: str = "", city: str = "",
                         contact_phone: str = "", about: str = "", judges: list[dict] | None = None,
                         contact_name: str = "", contact_role: str = "") -> dict:
    """An organizer asks to join Arbiter. The organization waits for a founder's approval; its creator becomes the owner."""
    base = slugify(name, "org")
    slug, n = base, 2
    while db.one("SELECT 1 AS x FROM organizations WHERE slug = ?", (slug,)):
        slug, n = f"{base}-{n}", n + 1
    org = db.insert("organizations", {
        "id": new_id(), "name": name.strip()[:120], "slug": slug, "kind": kind if kind in ORG_KINDS else "other",
        "website": website.strip()[:300], "city": city.strip()[:80], "contact_name": (contact_name or user.get("name", "")).strip()[:120],
        "contact_role": contact_role.strip()[:120],
        "contact_email": user["email"], "contact_phone": contact_phone.strip()[:30], "about": about.strip()[:2000],
        "status": "pending", "created_by": user["id"], "created_at": now(), "approved_by": "", "approved_at": ""})
    db.insert("org_members", {"org_id": org["id"], "user_id": user["id"], "role": "owner", "added_by": user["id"], "created_at": now()})
    db.audit("org_requested", user["email"], org_id=org["id"], name=org["name"])
    for j in judges or []:                                   # the organization's judges come with it
        add_org_judge(db, org, j["email"], name=j.get("name", ""), expertise=j.get("expertise", ""), added_by=user["email"],
                      title=j.get("title", ""), affiliation=j.get("affiliation", ""), linkedin=j.get("linkedin", ""))
    from . import mail
    for founder in sorted(founder_emails()):
        mail.send(db, founder, f"New organizer waiting: {org['name']}",
                  f"{user.get('name') or user['email']} ({user['email']}{', ' + org['contact_phone'] if org['contact_phone'] else ''}) "
                  f"asked to organize hackathons on Arbiter for {org['name']} ({org['kind']}{', ' + org['city'] if org['city'] else ''}).\n\n"
                  f"Approve or decline: {mail.base_url()}/founders", kind="org_requested", org_id=org["id"])
    return org


ORG_KINDS = ("college", "company", "community", "government", "other")


def set_org_status(db: DB, org_id: str, status: str, founder_email: str) -> None:
    if status not in ("approved", "suspended", "pending"):
        raise ValueError("bad status")
    values = {"status": status}
    if status == "approved":
        values.update(approved_by=founder_email, approved_at=now())
    db.update("organizations", {"id": org_id}, values)
    db.audit(f"org_{status}", founder_email, org_id=org_id)
    if status == "approved":
        from . import mail
        org = db.one("SELECT * FROM organizations WHERE id = ?", (org_id,))
        mail.send(db, org["contact_email"], f"{org['name']} is approved on Arbiter",
                  f"Welcome to Arbiter. You can now set up your hackathon, add your judges and invite your co-organizers:\n"
                  f"{mail.base_url()}/org/{org['slug']}", kind="org_approved", org_id=org_id)


def org_for_member(db: DB, user_id: str, slug: str) -> dict | None:
    """The organization with this slug, only if the user is one of its members (owner or admin). Founders reach every
    organization too (27 Nov: founders see everything, to support organizers); their role shows as 'founder'."""
    org = db.one("SELECT o.*, m.role AS my_role FROM organizations o JOIN org_members m ON m.org_id = o.id "
                 "WHERE o.slug = ? AND m.user_id = ?", (slug, user_id))
    if org:
        return org
    user = get_user(db, user_id)
    if user and is_founder(user["email"]):
        org = db.one("SELECT o.*, 'founder' AS my_role FROM organizations o WHERE o.slug = ?", (slug,))
    return org


# ---------------------------------------------------------------- roles
@dataclass
class Role:
    kind: str                     # founder | organizer | judge | student
    label: str
    url: str
    detail: str = ""
    pending: bool = False


@dataclass
class Roles:
    items: list[Role] = field(default_factory=list)

    def of(self, kind: str) -> list[Role]:
        return [r for r in self.items if r.kind == kind]

    @property
    def landing(self) -> str:
        """Where to go right after signing in."""
        usable = [r for r in self.items if not r.pending]
        if any(r.kind == "founder" for r in usable):
            return "/founders"
        if len(usable) == 1:
            return usable[0].url
        if len(usable) > 1:
            return "/choose"
        return "/welcome"


def roles_for(db: DB, user: dict) -> Roles:
    roles = Roles()
    if is_founder(user["email"]):
        roles.items.append(Role("founder", "Founders' console", "/founders", "Everything, across every organization"))
    for o in db.all("SELECT o.name, o.slug, o.status, m.role FROM org_members m JOIN organizations o ON o.id = m.org_id "
                    "WHERE m.user_id = ? ORDER BY o.created_at", (user["id"],)):
        if o["status"] == "suspended":
            continue
        roles.items.append(Role("organizer", o["name"], f"/org/{o['slug']}", "Organizer" if o["status"] == "approved"
                                else "Waiting for approval", pending=o["status"] != "approved"))
    for e in db.all("SELECT e.name, e.slug, o.status AS org_status FROM event_judges j JOIN events e ON e.id = j.event_id "
                    "JOIN organizations o ON o.id = e.org_id WHERE j.user_id = ? ORDER BY e.starts_at DESC", (user["id"],)):
        if e["org_status"] == "approved":
            roles.items.append(Role("judge", e["name"], f"/judge/{e['slug']}", "Judge"))
    for t in db.all("SELECT t.name AS team, e.name AS event, e.slug FROM team_members m JOIN teams t ON t.id = m.team_id "
                    "JOIN events e ON e.id = t.event_id WHERE m.user_id = ? ORDER BY t.created_at DESC", (user["id"],)):
        roles.items.append(Role("student", t["event"], f"/e/{t['slug']}/team", f"Team {t['team']}"))
    return roles


# ---------------------------------------------------------------- events (minimal for now; the setup flow comes next)
def create_event(db: DB, org: dict, user: dict, *, name: str, starts_at: str = "", ends_at: str = "") -> dict:
    base = slugify(name, "hackathon")
    slug, n = base, 2
    while db.one("SELECT 1 AS x FROM events WHERE slug = ?", (slug,)):
        slug, n = f"{base}-{n}", n + 1
    code = short_code()
    while db.one("SELECT 1 AS x FROM events WHERE join_code = ?", (code,)):
        code = short_code()
    ts = now()
    event = db.insert("events", {"id": new_id(), "org_id": org["id"], "name": name.strip()[:120], "slug": slug,
                                 "starts_at": starts_at, "ends_at": ends_at, "join_code": code, "created_by": user["id"],
                                 "created_at": ts, "updated_at": ts})
    db.audit("event_created", user["email"], org_id=org["id"], event_id=event["id"], name=event["name"])
    from . import events
    events.apply_defaults(db, event)
    for j in db.all("SELECT email FROM org_judges WHERE org_id = ? ORDER BY created_at", (org["id"],)):
        assign_judge(db, org, event, j["email"], user)       # every judge on the list judges it; the organizer can remove any
    return event


def invite_co_organizer(db: DB, org: dict, email: str, invited_by: dict) -> str:
    """'member' if they already have an account (added now), 'invited' if they will be added when they first sign in."""
    from . import mail
    email = email.strip().lower()
    user = db.one("SELECT id FROM users WHERE email = ?", (email,))
    if user:
        if db.one("SELECT 1 AS x FROM org_members WHERE org_id = ? AND user_id = ?", (org["id"], user["id"])):
            return "member"
        db.insert("org_members", {"org_id": org["id"], "user_id": user["id"], "role": "admin", "added_by": invited_by["id"],
                                  "created_at": now()})
        result = "member"
    else:
        if not db.one("SELECT 1 AS x FROM org_invites WHERE org_id = ? AND email = ?", (org["id"], email)):
            db.insert("org_invites", {"org_id": org["id"], "email": email, "role": "admin", "invited_by": invited_by["id"],
                                      "created_at": now()})
        result = "invited"
    mail.send(db, email, f"You're now an organizer of {org['name']} on Arbiter",
              f"{invited_by.get('name') or invited_by['email']} added you as an organizer of {org['name']}.\n"
              f"Sign in with this Google account ({email}): {mail.base_url()}/login", kind="co_organizer", org_id=org["id"])
    db.audit("co_organizer_added", invited_by["email"], org_id=org["id"], email=email)
    return result


def add_org_judge(db: DB, org: dict, email: str, *, name: str = "", expertise: str = "", affiliation: str = "",
                  phone: str = "", added_by: str = "", title: str = "", linkedin: str = "") -> bool:
    """Add a judge to the organization's judge list. False if they are already on it."""
    email = email.strip().lower()
    if db.one("SELECT 1 AS x FROM org_judges WHERE org_id = ? AND email = ?", (org["id"], email)):
        return False
    db.insert("org_judges", {"org_id": org["id"], "email": email, "name": name.strip()[:120], "expertise": expertise.strip()[:200],
                             "affiliation": affiliation.strip()[:120], "phone": phone.strip()[:30], "added_by": added_by,
                             "title": title.strip()[:160],
                             "linkedin": linkedin.strip()[:300] if linkedin.strip().startswith("https://") else "",
                             "created_at": now()})
    db.audit("judge_added", added_by, org_id=org["id"], email=email)
    return True


def remove_org_judge(db: DB, org: dict, email: str, actor: str) -> None:
    email = email.strip().lower()
    db.run("DELETE FROM event_judges WHERE email = ? AND event_id IN (SELECT id FROM events WHERE org_id = ?)", (email, org["id"]))
    db.run("DELETE FROM org_judges WHERE org_id = ? AND email = ?", (org["id"], email))
    db.audit("judge_removed", actor, org_id=org["id"], email=email)


def assign_judge(db: DB, org: dict, event: dict, email: str, actor: dict) -> bool:
    """Put a judge from the organization's list on one hackathon. Only judges on the list can be assigned."""
    from . import mail
    email = email.strip().lower()
    judge = db.one("SELECT * FROM org_judges WHERE org_id = ? AND email = ?", (org["id"], email))
    if not judge or event["org_id"] != org["id"]:
        return False
    if db.one("SELECT 1 AS x FROM event_judges WHERE event_id = ? AND email = ?", (event["id"], email)):
        return True
    existing = db.one("SELECT id FROM users WHERE email = ?", (email,))
    db.insert("event_judges", {"event_id": event["id"], "email": email, "user_id": existing["id"] if existing else "",
                               "name": judge["name"], "expertise": judge["expertise"], "invited_by": actor["email"], "created_at": now()})
    mail.send(db, email, f"You're a judge for {event['name']}",
              f"Hello{(' ' + judge['name'].split(' ')[0]) if judge['name'] else ''},\n\n{org['name']} has asked you to judge "
              f"{event['name']} on Arbiter. Arbiter reads every submission and tests every app, then gives you a short, calm "
              f"report on each team and the questions worth asking. You decide.\n\nSign in with this Google account ({email}): "
              f"{mail.base_url()}/login", kind="judge_assigned", org_id=org["id"], event_id=event["id"])
    db.audit("judge_assigned", actor["email"], org_id=org["id"], event_id=event["id"], email=email)
    return True


def unassign_judge(db: DB, org: dict, event: dict, email: str, actor: str) -> None:
    if event["org_id"] != org["id"]:
        return
    db.run("DELETE FROM event_judges WHERE event_id = ? AND email = ?", (event["id"], email.strip().lower()))
    db.audit("judge_unassigned", actor, org_id=org["id"], event_id=event["id"], email=email)


def event_for_judge(db: DB, user_id: str, slug: str) -> dict | None:
    return db.one("SELECT e.* FROM events e JOIN event_judges j ON j.event_id = e.id JOIN organizations o ON o.id = e.org_id "
                  "WHERE e.slug = ? AND j.user_id = ? AND o.status = 'approved'", (slug, user_id))


def team_for_student(db: DB, user_id: str, event_slug: str) -> dict | None:
    return db.one("SELECT t.*, e.name AS event_name, e.slug AS event_slug FROM teams t JOIN team_members m ON m.team_id = t.id "
                  "JOIN events e ON e.id = t.event_id WHERE e.slug = ? AND m.user_id = ?", (event_slug, user_id))
