"""Users, organizations and roles.

One Google account can hold several roles at once: a founder (fixed email list), an organizer (member of an approved
organization), a judge (invited by email to an event) and a student (member of a team). Everything an organizer, judge or
student may see is reached through these memberships, so one organization never sees another's data."""
from __future__ import annotations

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
    return user


# ---------------------------------------------------------------- organizations
def request_organization(db: DB, user: dict, *, name: str, kind: str, website: str = "", city: str = "",
                         contact_phone: str = "", about: str = "") -> dict:
    """An organizer asks to join Arbiter. The organization waits for a founder's approval; its creator becomes the owner."""
    base = slugify(name, "org")
    slug, n = base, 2
    while db.one("SELECT 1 AS x FROM organizations WHERE slug = ?", (slug,)):
        slug, n = f"{base}-{n}", n + 1
    org = db.insert("organizations", {
        "id": new_id(), "name": name.strip()[:120], "slug": slug, "kind": kind if kind in ORG_KINDS else "other",
        "website": website.strip()[:300], "city": city.strip()[:80], "contact_name": user.get("name", ""),
        "contact_email": user["email"], "contact_phone": contact_phone.strip()[:30], "about": about.strip()[:2000],
        "status": "pending", "created_by": user["id"], "created_at": now(), "approved_by": "", "approved_at": ""})
    db.insert("org_members", {"org_id": org["id"], "user_id": user["id"], "role": "owner", "added_by": user["id"], "created_at": now()})
    db.audit("org_requested", user["email"], org_id=org["id"], name=org["name"])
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


def org_for_member(db: DB, user_id: str, slug: str) -> dict | None:
    """The organization with this slug, only if the user is one of its members (owner or admin)."""
    return db.one("SELECT o.*, m.role AS my_role FROM organizations o JOIN org_members m ON m.org_id = o.id "
                  "WHERE o.slug = ? AND m.user_id = ?", (slug, user_id))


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
    return event


def invite_judge(db: DB, event: dict, email: str, *, name: str = "", invited_by: str = "") -> None:
    email = email.strip().lower()
    if db.one("SELECT 1 AS x FROM event_judges WHERE event_id = ? AND email = ?", (event["id"], email)):
        return
    existing = db.one("SELECT id FROM users WHERE email = ?", (email,))
    db.insert("event_judges", {"event_id": event["id"], "email": email, "user_id": existing["id"] if existing else "",
                               "name": name.strip()[:120], "expertise": "", "invited_by": invited_by, "created_at": now()})


def event_for_judge(db: DB, user_id: str, slug: str) -> dict | None:
    return db.one("SELECT e.* FROM events e JOIN event_judges j ON j.event_id = e.id JOIN organizations o ON o.id = e.org_id "
                  "WHERE e.slug = ? AND j.user_id = ? AND o.status = 'approved'", (slug, user_id))


def team_for_student(db: DB, user_id: str, event_slug: str) -> dict | None:
    return db.one("SELECT t.*, e.name AS event_name, e.slug AS event_slug FROM teams t JOIN team_members m ON m.team_id = t.id "
                  "JOIN events e ON e.id = t.event_id WHERE e.slug = ? AND m.user_id = ?", (event_slug, user_id))
