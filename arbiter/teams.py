"""Teams: joining a hackathon, the project page, and submissions per round.

A team is created by one student (the lead) and joined by others with the team's invite code. What a team says about itself
(project, problem statement or track, repository, live link, answers) is the 'promise' the agent later checks."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import clock, events as ev
from .db import DB, new_id, now, short_code, slugify

GITHUB_RE = re.compile(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$")
GH_USER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.I)
OPEN_STATUSES = ("ready", "live")                     # teams may join and submit
ALLOWED_UPLOADS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".pdf": "application/pdf",
                   ".md": "text/markdown", ".txt": "text/plain", ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
MAX_FILE, MAX_TEAM_FILES = 2 * 1024 * 1024, 10 * 1024 * 1024


def looks_like(ext: str, data: bytes) -> bool:
    """11 Dec (audit BUG-022): the file's first bytes (its "magic number") match what its name says, so a program renamed
    "deck.pdf" is refused. Text must be real UTF-8 text, with no zero bytes."""
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".pdf":
        return data.lstrip()[:5] == b"%PDF-"
    if ext == ".pptx":
        return data.startswith(b"PK\x03\x04")                  # a .pptx is a zip file
    if ext in (".md", ".txt"):
        if b"\x00" in data:
            return False
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return True
    return False


def upload_root() -> Path:
    return Path(os.getenv("ARBITER_UPLOADS", str(Path(__file__).resolve().parent.parent / "uploads")))


def parse_repo(url: str) -> tuple[str, str] | None:
    m = GITHUB_RE.match((url or "").strip())
    return (m.group(1), m.group(2)) if m else None


def event_by_slug(db: DB, slug: str) -> dict | None:
    return db.one("SELECT e.*, o.name AS org_name, o.slug AS org_slug FROM events e JOIN organizations o ON o.id = e.org_id "
                  "WHERE e.slug = ? AND o.status = 'approved'", (slug,))


def my_team(db: DB, event_id: str, user_id: str) -> dict | None:
    return db.one("SELECT t.* FROM teams t JOIN team_members m ON m.team_id = t.id WHERE t.event_id = ? AND m.user_id = ?",
                  (event_id, user_id))


def members(db: DB, team_id: str) -> list[dict]:
    return db.all("SELECT u.id, u.name, u.email, m.github_username, m.role, m.joined_via, m.joined_at FROM team_members m "
                  "JOIN users u ON u.id = m.user_id "
                  "WHERE m.team_id = ? ORDER BY CASE m.role WHEN 'lead' THEN 0 ELSE 1 END, m.joined_at", (team_id,))


def create_team(db: DB, event: dict, user: dict, *, name: str, github_username: str = "") -> dict:
    if event["status"] not in OPEN_STATUSES:
        raise ValueError("This hackathon is not open for teams yet.")
    if my_team(db, event["id"], user["id"]):
        raise ValueError("You are already in a team for this hackathon.")
    name = name.strip()[:60]
    if len(name) < 2:
        raise ValueError("Please give your team a name.")
    if db.one("SELECT 1 AS x FROM teams WHERE event_id = ? AND lower(name) = lower(?)", (event["id"], name)):
        raise ValueError("Another team already has that name.")
    base = slugify(name, "team")
    slug, n = base, 2
    while db.one("SELECT 1 AS x FROM teams WHERE event_id = ? AND slug = ?", (event["id"], slug)):
        slug, n = f"{base}-{n}", n + 1
    code = short_code(6)
    while db.one("SELECT 1 AS x FROM teams WHERE invite_code = ?", (code,)):
        code = short_code(6)
    team = {"id": new_id(), "event_id": event["id"], "name": name, "slug": slug, "invite_code": code,
            "paid_status": "unpaid" if event["payer"] == "teams" else "organizer", "created_by": user["id"],
            "gallery_visible": 0, "created_at": now()}                                     # public only if the team says so
    # 11 Dec (audit BUG-006): a double click sends two "create" at once; both pass the checks above before either commits.
    # The database's own rules decide: the second team (same slug) or the second membership (same person) is not written.
    if not db.insert_ignore("teams", team):
        if my_team(db, event["id"], user["id"]):
            raise ValueError("You are already in a team for this hackathon.")
        raise ValueError("Another team already has that name.")
    if not _add_member(db, team, user, github_username, "lead", "created"):
        db.run("DELETE FROM teams WHERE id = ?", (team["id"],))              # the other click's team is the one kept
        raise ValueError("You are already in a team for this hackathon.")
    db.audit("team_created", user["email"], org_id=event["org_id"], event_id=event["id"], team=name)
    return team


def add_teams_by_organizer(db: DB, event: dict, organizer: dict, text: str) -> tuple[list[str], list[str]]:
    """27 Nov: organizers who collected entries elsewhere (Devfolio, a Google Form) add teams themselves, one per line:
    'Team name, https://github.com/owner/repo, https://live-site (optional)'. Each is entered as submitted for every round.
    Returns (added team names, problems)."""
    if event["status"] not in OPEN_STATUSES:
        return [], ["Teams can be added while the hackathon is open or running."]
    added, problems = [], []
    phases = db.all("SELECT * FROM phases WHERE event_id = ? ORDER BY position", (event["id"],))
    for n, line in enumerate((text or "").splitlines()[:300], 1):
        parts = [p.strip() for p in re.split(r"[,\t|]", line) if p.strip()]
        if not parts:
            continue
        repo = next((p for p in parts if parse_repo(p)), "")
        live = next((p for p in parts if URL_RE.match(p) and not parse_repo(p)), "")
        name = next((p for p in parts if p not in (repo, live)), "")
        if not repo:
            problems.append(f"Line {n}: no GitHub repository link (like https://github.com/owner/project).")
            continue
        owner, project = parse_repo(repo)
        name = (name or project)[:60]
        if db.one("SELECT 1 AS x FROM teams WHERE event_id = ? AND (lower(name) = lower(?) OR repo_url = ?)", (event["id"], name, repo)):
            problems.append(f"Line {n}: {name} is already here.")
            continue
        base = slugify(name, "team")
        slug, k = base, 2
        while db.one("SELECT 1 AS x FROM teams WHERE event_id = ? AND slug = ?", (event["id"], slug)):
            slug, k = f"{base}-{k}", k + 1
        code = short_code(6)
        while db.one("SELECT 1 AS x FROM teams WHERE invite_code = ?", (code,)):
            code = short_code(6)
        team = db.insert("teams", {"id": new_id(), "event_id": event["id"], "name": name, "slug": slug, "invite_code": code,
                                   "paid_status": "organizer", "created_by": organizer["id"], "created_at": now()})
        db.update("teams", {"id": team["id"]}, {"project_name": project.replace("-", " ").replace("_", " ")[:80], "repo_url": repo,
                                               "live_url": live})
        for phase in phases:
            sub = submission(db, team, phase)
            db.update("submissions", {"id": sub["id"]}, {"status": "submitted", "submitted_at": now()})
        db.audit("team_added_by_organizer", organizer["email"], org_id=event["org_id"], event_id=event["id"], team=name, repo=repo)
        added.append(name)
    return added, problems


def join_team(db: DB, event: dict, user: dict, code: str, github_username: str = "") -> dict:
    if event["status"] not in OPEN_STATUSES:
        raise ValueError("This hackathon is not open for teams yet.")
    if my_team(db, event["id"], user["id"]):
        raise ValueError("You are already in a team for this hackathon.")
    team = db.one("SELECT * FROM teams WHERE event_id = ? AND invite_code = ?", (event["id"], (code or "").strip().upper()))
    if not team:
        raise ValueError("No team with that code in this hackathon. Ask your team lead for it.")
    from .db import lock_row
    lock_row(db, "teams", team["id"])          # 11 Dec (audit BUG-007): two joins for the last place wait for each other here
    if db.value("SELECT COUNT(*) AS n FROM team_members WHERE team_id = ?", (team["id"],), 0) >= int(event["team_max"]):
        raise ValueError(f"That team is full ({event['team_max']} people).")
    if not _add_member(db, team, user, github_username, "member", "team_code"):
        raise ValueError("You are already in a team for this hackathon.")
    db.audit("team_joined", user["email"], org_id=event["org_id"], event_id=event["id"], team=team["name"], via="team_code")
    return team


def _add_member(db: DB, team: dict, user: dict, github_username: str, role: str, via: str = "") -> bool:
    """False when the person is already in a team of this hackathon (the database's one-team-per-person rule said no)."""
    gh = (github_username or "").strip().lstrip("@")
    if gh and not GH_USER_RE.fullmatch(gh):
        raise ValueError("That GitHub username doesn't look right.")
    return db.insert_ignore("team_members", {"team_id": team["id"], "user_id": user["id"], "github_username": gh, "role": role,
                                             "joined_at": now(), "joined_via": via, "event_id": team["event_id"]})


def with_https(value: str) -> str:
    """Students type "youtube.com/..." or "github.com/..."; add the https:// they left out (27 Nov)."""
    value = (value or "").strip()
    if value and "://" not in value and "." in value.split("/")[0] and " " not in value:
        return "https://" + value
    return value


def save_profile(db: DB, event: dict, team: dict, form, user_id: str) -> list[str]:
    """Save the project page. Returns problems to show (the rest is saved)."""
    problems, values = [], {}
    values["project_name"] = form.get("project_name", "").strip()[:80]
    values["tagline"] = form.get("tagline", "").strip()[:80]
    values["own_idea"] = form.get("own_idea", "").strip()[:2000]
    ps = form.get("problem_statement_id", "")
    values["problem_statement_id"] = ps if ps and ev.owned(db, "problem_statements", ps, event) else ""
    tr = form.get("track_id", "")
    values["track_id"] = tr if tr and ev.owned(db, "tracks", tr, event) else ""
    repo = with_https(form.get("repo_url", ""))
    if repo and not parse_repo(repo):
        problems.append("The repository must be a GitHub link like https://github.com/you/project")
    else:
        values["repo_url"] = repo
    live = with_https(form.get("live_url", ""))
    if live and not URL_RE.match(live):
        problems.append("The live link must start with https://")
    else:
        values["live_url"] = live
    db.update("teams", {"id": team["id"]}, values)
    gh = form.get("github_username", "").strip().lstrip("@")
    if gh:
        if GH_USER_RE.fullmatch(gh):
            db.run("UPDATE team_members SET github_username = ? WHERE team_id = ? AND user_id = ?", (gh, team["id"], user_id))
        else:
            problems.append("That GitHub username doesn't look right.")
    return problems


# ---------------------------------------------------------------- rounds
def round_state(event: dict, phase: dict) -> str:
    """not_open | open | late (open, marked late) | closed."""
    tzn = event.get("timezone") or "Asia/Kolkata"
    if event["status"] not in OPEN_STATUSES and event["status"] not in ("judging",):
        return "not_open"
    if phase.get("opens_at") and not clock.passed(phase["opens_at"], tzn):
        return "not_open"
    if phase.get("deadline") and clock.passed(phase["deadline"], tzn):
        return "late" if phase["late_allowed"] and event["status"] in OPEN_STATUSES else "closed"
    return "open" if event["status"] in OPEN_STATUSES else "closed"


def submission(db: DB, team: dict, phase: dict) -> dict:
    sub = db.one("SELECT * FROM submissions WHERE team_id = ? AND phase_id = ?", (team["id"], phase["id"]))
    if not sub:
        fresh = {"id": new_id(), "team_id": team["id"], "phase_id": phase["id"], "status": "draft",
                 "submitted_at": "", "updated_at": now(), "late": 0, "deadline_commit_sha": ""}
        if db.insert_ignore("submissions", fresh):          # 11 Dec: a teammate may have made it a moment ago
            return fresh
        sub = db.one("SELECT * FROM submissions WHERE team_id = ? AND phase_id = ?", (team["id"], phase["id"]))
    return sub


def answers(db: DB, submission_id: str) -> dict:
    return {r["field_id"]: r["value"] for r in db.all("SELECT field_id, value FROM answers WHERE submission_id = ?", (submission_id,))}


def _clean_answer(field: dict, form) -> tuple[str, str]:
    """(stored value, problem) for one question."""
    fid, ftype = field["id"], field["type"]
    limit = int(field["max_len"] or 0) or 8000
    if ftype in ("multi_choice", "chips"):
        options = json.loads(field["options"] or "[]")
        picked = [v.strip()[:60] for v in form.getlist(f"f_{fid}") if v.strip()]
        extra = [v.strip()[:60] for v in form.get(f"f_{fid}_extra", "").split(",") if v.strip()] if ftype == "chips" else []
        if ftype == "multi_choice":
            picked = [p for p in picked if p in options]
        value = list(dict.fromkeys(picked + extra))[:40]
        return json.dumps(value), ("" if value or not field["required"] else f"“{field['label']}” is required.")
    if ftype == "metrics":
        names = json.loads(field["options"] or "[]")
        data = {}
        for i, name in enumerate(names):
            raw = form.get(f"f_{fid}_{i}", "").strip().replace(",", "")
            if raw:
                try:
                    data[name] = float(raw) if "." in raw else int(raw)
                except ValueError:
                    return "", f"“{name}” must be a number."
        return json.dumps(data), ""
    value = form.get(f"f_{fid}", "").strip()
    if ftype in ("url", "video_url"):
        value = with_https(value)
    if ftype == "yes_no":
        value = "yes" if value == "yes" else ("no" if value == "no" else "")
    elif ftype == "number" and value:
        try:
            float(value)
        except ValueError:
            return "", f"“{field['label']}” must be a number."
    elif ftype in ("url", "video_url") and value and not URL_RE.match(value):
        return "", f"“{field['label']}” must be a link starting with https://"
    elif ftype == "choice" and value and value not in json.loads(field["options"] or "[]"):
        value = ""
    value = value[:limit]
    if field["required"] and not value and ftype != "file":
        return value, f"“{field['label']}” is required."
    return value, ""


def save_answers(db: DB, event: dict, team: dict, phase: dict, form, *, submit: bool) -> list[str]:
    state = round_state(event, phase)
    if state in ("not_open", "closed"):
        raise ValueError("This round is not open.")
    sub = submission(db, team, phase)
    fields = db.all("SELECT * FROM form_fields WHERE event_id = ? AND phase_id = ? ORDER BY position", (event["id"], phase["id"]))
    problems = []
    for field in fields:
        if field["type"] == "file":
            continue
        value, problem = _clean_answer(field, form)
        if problem:
            problems.append(problem)
        # 11 Dec (audit BUG-001): one statement (an upsert). DELETE then INSERT let two teammates saving at once both
        # delete, then both insert: the second insert broke the primary key and their save ended on an error page.
        db.run("INSERT INTO answers (submission_id, field_id, value, updated_at) VALUES (?, ?, ?, ?) "
               "ON CONFLICT (submission_id, field_id) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
               (sub["id"], field["id"], value, now()))
    if submit:
        for field in fields:
            if field["type"] == "file" and field["required"] and not db.one(
                    "SELECT 1 AS x FROM attachments WHERE submission_id = ? AND field_id = ?", (sub["id"], field["id"])):
                problems.append(f"“{field['label']}” needs a file.")
        if not team.get("repo_url"):
            problems.append("Add your GitHub repository on your project page first.")
    values = {"updated_at": now()}
    if submit and not problems:
        values.update(status="submitted", submitted_at=now(), late=1 if state == "late" else 0)
    db.update("submissions", {"id": sub["id"]}, values)
    return problems


def save_upload(db: DB, event: dict, team: dict, phase: dict, field: dict, storage) -> str:
    """Store one uploaded file. Returns a problem or ''."""
    if round_state(event, phase) in ("not_open", "closed"):
        return "This round is not open."
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", storage.filename or "file")[-100:]
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_UPLOADS:
        return "Please upload an image, PDF, slides (.pptx) or a text file."
    data = storage.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        return "Each file can be at most 2 MB."
    if not looks_like(ext, data):
        return f"This file doesn't look like a {ext[1:].upper()} file inside. Please upload the file itself, not a renamed one."
    used = db.value("SELECT COALESCE(SUM(size_bytes), 0) AS n FROM attachments WHERE team_id = ?", (team["id"],), 0)
    if used + len(data) > MAX_TEAM_FILES:
        return "Your team has used its 10 MB of files."
    sub = submission(db, team, phase)
    key = f"{event['id']}/{team['id']}/{new_id()}{ext}"
    from . import files
    files.put(db, key, data, ALLOWED_UPLOADS[ext])
    db.insert("attachments", {"id": new_id(), "team_id": team["id"], "submission_id": sub["id"], "field_id": field["id"],
                              "filename": name, "mime": ALLOWED_UPLOADS[ext], "size_bytes": len(data), "storage_key": key,
                              "created_at": now()})
    return ""


# ---------------------------------------------------------------- 11 Dec (audit BUG-016): the organizer's live-day controls
def set_withdrawn(db: DB, event: dict, team: dict, withdrawn: bool, by_email: str) -> str:
    """Withdraw a team (it is no longer watched, judged, ranked or awarded; its people and work stay) or bring it back.
    Returns a problem or ''."""
    if event["status"] in ("results", "closed"):
        return "The results are out: a team can't be withdrawn now."
    status = "withdrawn" if withdrawn else "active"
    db.update("teams", {"id": team["id"]}, {"status": status})
    if withdrawn:
        db.run("DELETE FROM ranking WHERE event_id = ? AND team_id = ?", (event["id"], team["id"]))     # out of the order
        db.run("DELETE FROM shortlist WHERE event_id = ? AND team_id = ?", (event["id"], team["id"]))
    db.audit("team_withdrawn" if withdrawn else "team_restored", by_email, org_id=event["org_id"], event_id=event["id"],
             team=team["name"])
    return ""


def remove_member(db: DB, event: dict, team: dict, user_id: str, by_email: str) -> str:
    """Take one person out of a team (they may then join another). If they led it, the longest-standing member leads.
    Returns a problem or ''."""
    if event["status"] in ("results", "closed"):
        return "The results are out: the teams can't change now."
    row = db.one("SELECT m.role, u.email FROM team_members m JOIN users u ON u.id = m.user_id WHERE m.team_id = ? AND m.user_id = ?",
                 (team["id"], user_id))
    if not row:
        return "That person isn't in this team."
    db.run("DELETE FROM team_members WHERE team_id = ? AND user_id = ?", (team["id"], user_id))
    if row["role"] == "lead":
        nxt = db.one("SELECT user_id FROM team_members WHERE team_id = ? ORDER BY joined_at LIMIT 1", (team["id"],))
        if nxt:
            db.run("UPDATE team_members SET role = 'lead' WHERE team_id = ? AND user_id = ?", (team["id"], nxt["user_id"]))
    db.audit("member_removed", by_email, org_id=event["org_id"], event_id=event["id"], team=team["name"], member=row["email"])
    return ""
