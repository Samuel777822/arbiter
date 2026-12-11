"""Setting up a hackathon. One general model for every kind of event: an open theme ("build anything deployable"), fixed
problem statements, tracks, sponsor challenges, or a mix, optionally startup-style (traction, revenue). The organizer fills ten
short sections; good defaults are put in place so nobody starts from an empty page. Everything here is the agent's rulebook
later: criteria, what teams promised, what they must deliver, and the rules they must follow."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from .db import DB, new_id, now

SECTIONS = [
    ("basics", "The basics", "Name, a one-line description and who is organizing."),
    ("format", "Format and dates", "Online or offline, when it starts and ends, how many teams you expect."),
    ("kind", "Kind of hackathon", "An open theme, problem statements, tracks, sponsor challenges, or a mix."),
    ("rounds", "Rounds and deadlines", "Each submission round and its deadline."),
    ("submit", "What teams submit", "The questions teams answer and the links they give, per round."),
    ("judging", "Judging and prizes", "What judges look for, how much each counts, and who wins what."),
    ("rules", "Rules", "Team size, AI tools, code written before the event, templates, private repositories."),
    ("judges", "Judges", "Who judges this hackathon, from your organization's judge list."),
    ("expect", "Your expectations", "What a winning project looks like to you, and what you want from Arbiter."),
    ("review", "Review and quote", "Check everything and ask for a price."),
]
SECTION_KEYS = [s[0] for s in SECTIONS]

STATUSES = ("draft", "quote_requested", "quoted", "ready", "live", "judging", "results", "closed")
FORMATS = {"offline": "In person", "online": "Online", "hybrid": "Hybrid"}
AUDIENCES = {"school": "School students", "college": "College students", "open": "Open to everyone",
             "company-internal": "Employees (internal)", "professionals": "Professionals"}
TYPES = {"open": ("An open theme", "Teams build anything they like (often: anything deployable)."),
         "problem_statements": ("Problem statements", "You give problems; each team picks one and solves it."),
         "tracks": ("Tracks", "Themes such as HealthTech or FinTech, each judged within its track."),
         "sponsor_challenges": ("Sponsor challenges", "Sponsors set challenges, usually about using their product."),
         "mixed": ("A mix", "For example tracks with problem statements inside, plus sponsor prizes.")}
PROJECT_KINDS = {"web": "Websites and web apps", "mobile": "Mobile apps", "ai_ml": "AI and machine learning",
                 "hardware_iot": "Hardware and IoT", "blockchain": "Blockchain", "game": "Games", "data": "Data and analytics",
                 "cli": "Tools, libraries and APIs", "other": "Something else"}
POLICIES = {
    "ai_tools_policy": ("AI coding tools (ChatGPT, Copilot, Cursor…)", {"allowed": "Allowed", "declare": "Allowed, but teams must say which",
                                                                        "not_allowed": "Not allowed"}),
    "prior_code_policy": ("Code written before the hackathon", {"not_allowed": "Not allowed: everything is built during the event",
                                                               "declare": "Allowed if teams say what existed before",
                                                               "allowed": "Allowed"}),
    "templates_policy": ("Starter templates and boilerplates", {"allowed": "Allowed", "declare": "Allowed if declared",
                                                               "not_allowed": "Not allowed"}),
    "repo_visibility": ("Repositories", {"either": "Public or private", "public": "Must be public", "private": "May be private"}),
}
WANTS = {"ranking": "A recommended shortlist", "judge_questions": "Questions for judges to ask each team",
         "cheating_checks": "Checks for code written before the event", "live_progress": "Live progress during the event",
         "team_feedback": "A feedback report for every team afterwards", "sponsor_report": "A report for sponsors"}
FIELD_TYPES = {"short_text": "Short answer", "long_text": "Long answer", "url": "Link", "video_url": "Video link",
               "number": "Number", "yes_no": "Yes or no", "choice": "Pick one", "multi_choice": "Pick several",
               "chips": "Tags (pick or add)", "file": "File upload", "metrics": "Numbers (e.g. visitors, sign-ups)", "date": "Date"}
AI_USES = {"verify": "Check it against the code and the app", "context": "Read it for context", "score": "Use it in the score",
           "none": "Ignore it (for organizers only)"}
PRIZE_KINDS = {"winner": "Winners", "mention": "Special mention", "track": "Track prize", "sponsor": "Sponsor prize",
               "special": "Special award"}

TECH_CHIPS = ["React", "Next.js", "Vue", "Angular", "Svelte", "Node.js", "Python", "FastAPI", "Django", "Flask", "Java",
              "Spring", "Go", "Rust", "Flutter", "React Native", "Kotlin", "Swift", "PostgreSQL", "MySQL", "MongoDB", "Firebase",
              "Supabase", "Redis", "Docker", "TensorFlow", "PyTorch", "Arduino", "Raspberry Pi", "Solidity"]
AI_CHIPS = ["ChatGPT", "Claude", "Gemini", "GitHub Copilot", "Cursor", "v0", "Bolt", "Lovable", "Hugging Face", "LangChain",
            "LlamaIndex", "Midjourney", "Stable Diffusion", "None"]

# The default questions every submission round starts with (organizers add, edit, reorder or remove them).
DEFAULT_FIELDS = [
    ("elevator_pitch", "Elevator pitch", "In 2-3 sentences: what it does, who it is for, why it matters.", "long_text", 1, 600, [], "context"),
    ("target_users", "Who is it for?", "Be specific.", "short_text", 0, 300, [], "context"),
    ("description", "Full description", "The problem, your approach, what you built, what you learned.", "long_text", 1, 8000, [], "verify"),
    ("tech_stack", "Tech stack", "Languages, frameworks, databases and tools you used.", "chips", 1, 0, TECH_CHIPS, "verify"),
    ("ai_tools", "AI tools used", "AI tools or models used to build or power the project.", "chips", 0, 0, AI_CHIPS, "verify"),
    ("demo_video", "Demo video", "Under 5 minutes. YouTube, Loom or Drive, open to anyone with the link.", "video_url", 0, 500, [], "verify"),
    ("limitations", "Known limitations", "What is unfinished or does not work yet. Honesty helps your score.", "long_text", 0, 3000, [], "context"),
    ("slides", "Slides, pitch deck or screenshots", "Optional. PDF, PowerPoint or images, if you made them.", "file", 0, 0, [], "context"),
]
STARTUP_FIELDS = [
    ("monetization", "How will it make money?", "Your plan to make this sustainable.", "long_text", 0, 3000, [], "context"),
    ("traction_plan", "Where will your first users come from?", "", "long_text", 0, 3000, [], "context"),
]
TRACTION_FIELDS = [
    ("metrics", "Your numbers", "Visitors, sign-ups, active users, revenue: whatever tells your story.", "metrics", 0, 0,
     ["Unique visitors", "Sign-ups", "Active users", "Revenue (₹)"], "context"),
    ("learnings", "What did you learn launching it?", "", "long_text", 0, 3000, [], "context"),
]
DEFAULT_CRITERIA = [
    ("It works", "The live app and its main flow work; it builds and its tests pass.", 25, "both"),
    ("Fits the brief", "It answers the theme, track or problem statement it chose.", 20, "both"),
    ("Technical quality", "Architecture, code quality, security and sensible choices.", 20, "both"),
    ("Originality", "A fresh idea or a fresh take on a known one.", 15, "judges"),
    ("Completeness and polish", "Finished, usable, works on phones, few rough edges.", 10, "both"),
    ("Presentation", "Clear demo, honest README, a pitch that explains it.", 10, "judges"),
]
STARTUP_CRITERIA = [("Business potential", "Real users, a believable way to make money, early traction.", 15, "both")]


# ---------------------------------------------------------------- loading
def load(db: DB, event: dict) -> dict:
    """The whole setup of one event, for pages and for the agent."""
    eid = event["id"]
    return {
        "event": event,
        "settings": json.loads(event.get("settings") or "{}"),
        "kinds": json.loads(event.get("project_kinds") or "[]"),
        "wants": json.loads(event.get("wants") or "[]"),
        "tracks": db.all("SELECT * FROM tracks WHERE event_id = ? ORDER BY position, name", (eid,)),
        "problems": db.all("SELECT * FROM problem_statements WHERE event_id = ? ORDER BY position, code", (eid,)),
        "phases": db.all("SELECT * FROM phases WHERE event_id = ? ORDER BY position, deadline", (eid,)),
        "fields": db.all("SELECT * FROM form_fields WHERE event_id = ? ORDER BY phase_id, position", (eid,)),
        "criteria": db.all("SELECT * FROM criteria WHERE event_id = ? ORDER BY position", (eid,)),
        "prizes": db.all("SELECT * FROM prizes WHERE event_id = ? ORDER BY position", (eid,)),
        "judges": db.all("SELECT * FROM event_judges WHERE event_id = ? ORDER BY created_at", (eid,)),
    }


def completeness(setup: dict) -> dict[str, list[str]]:
    """For each section, what is still missing (an empty list = done). Plain sentences, shown to the organizer."""
    e, missing = setup["event"], {k: [] for k in SECTION_KEYS}
    if not e.get("tagline"):
        missing["basics"].append("A one-line description")
    if not (e.get("starts_at") and e.get("ends_at")):
        missing["format"].append("Start and end date and time")
    elif e["ends_at"] <= e["starts_at"]:
        missing["format"].append("The end must be after the start")
    if not e.get("expected_teams_max"):
        missing["format"].append("How many teams you expect")
    if not setup["kinds"]:
        missing["format"].append("What kinds of projects teams will build")
    t = e.get("hackathon_type")
    if t in ("problem_statements", "mixed") and not setup["problems"]:
        missing["kind"].append("At least one problem statement")
    if t in ("tracks", "mixed") and not setup["tracks"]:
        missing["kind"].append("At least one track")
    if t == "sponsor_challenges" and not setup["tracks"]:
        missing["kind"].append("At least one sponsor challenge")
    if not setup["phases"]:
        missing["rounds"].append("At least one submission round")
    for p in setup["phases"]:
        if not p["deadline"]:
            missing["rounds"].append(f"A deadline for “{p['name']}”")
    if not any(f["phase_id"] for f in setup["fields"]):
        missing["submit"].append("At least one question for teams")
    if not setup["criteria"]:
        missing["judging"].append("At least one judging criterion")
    if sum(c["weight"] for c in setup["criteria"]) <= 0:
        missing["judging"].append("Criteria weights")
    if not setup["prizes"]:
        missing["judging"].append("Who gets recognized (e.g. top 3)")
    if not setup["judges"]:
        missing["judges"].append("At least one judge")
    if not e.get("winning_looks_like"):
        missing["expect"].append("A sentence on what a winning project looks like")
    for k in SECTION_KEYS[:-1]:
        if missing[k]:
            missing["review"].append(dict((s[0], s[1]) for s in SECTIONS)[k])
    return missing


# ---------------------------------------------------------------- defaults when a hackathon is created
def apply_defaults(db: DB, event: dict) -> None:
    """A ready draft: one submission round with good default questions, balanced criteria, and 'top 3' winners."""
    db.update("events", {"id": event["id"]}, {"payer": "teams"})          # 27 Nov: each team pays; the organizer pays nothing
    phase = add_phase(db, event, "Final submission", deadline=event.get("ends_at") or "")
    for pos, f in enumerate(DEFAULT_FIELDS):
        _insert_field(db, event, phase["id"], f, pos)
    for pos, (name, desc, weight, how) in enumerate(DEFAULT_CRITERIA):
        db.insert("criteria", {"id": new_id(), "event_id": event["id"], "track_id": "", "name": name, "description": desc,
                               "weight": weight, "how_checked": how, "position": pos})
    db.insert("prizes", {"id": new_id(), "event_id": event["id"], "name": "Winners", "kind": "winner", "places": 3,
                         "track_id": "", "reward": "", "position": 0})


def make_startup_style(db: DB, event: dict) -> None:
    """Startup-style hackathons (like RevHack): business questions, a traction round, and a business criterion."""
    setup = load(db, event)
    keys = {f["key"] for f in setup["fields"]}
    first = setup["phases"][0] if setup["phases"] else add_phase(db, event, "Build submission")
    for pos, f in enumerate(STARTUP_FIELDS, start=50):
        if f[0] not in keys:
            _insert_field(db, event, first["id"], f, pos)
    if not any(p["name"].lower().startswith("traction") for p in setup["phases"]):
        traction = add_phase(db, event, "Traction submission", deadline="")
        for pos, f in enumerate(TRACTION_FIELDS):
            _insert_field(db, event, traction["id"], f, pos)
    if not any(c["name"] == STARTUP_CRITERIA[0][0] for c in setup["criteria"]):
        name, desc, weight, how = STARTUP_CRITERIA[0]
        db.insert("criteria", {"id": new_id(), "event_id": event["id"], "track_id": "", "name": name, "description": desc,
                               "weight": weight, "how_checked": how, "position": len(setup["criteria"])})
    settings = json.loads(event.get("settings") or "{}")
    settings["startup_style"] = True
    db.update("events", {"id": event["id"]}, {"settings": json.dumps(settings), "updated_at": now()})


def _insert_field(db: DB, event: dict, phase_id: str, f: tuple, pos: int) -> dict:
    key, label, help_, ftype, required, max_len, options, ai_use = f
    return db.insert("form_fields", {"id": new_id(), "event_id": event["id"], "phase_id": phase_id, "key": key, "label": label,
                                     "help": help_, "type": ftype, "required": required, "max_len": max_len,
                                     "options": json.dumps(options), "ai_use": ai_use, "public": 1 if ai_use != "none" else 0,
                                     "position": pos})


# ---------------------------------------------------------------- edits (each one checks the row belongs to this event)
def add_phase(db: DB, event: dict, name: str, *, deadline: str = "", opens_at: str = "", late_allowed: int = 0) -> dict:
    pos = db.value("SELECT COUNT(*) AS n FROM phases WHERE event_id = ?", (event["id"],), 0)
    return db.insert("phases", {"id": new_id(), "event_id": event["id"], "name": name.strip()[:80] or "Submission",
                                "opens_at": opens_at, "deadline": deadline, "late_allowed": late_allowed, "judged": 1,
                                "position": pos})


def owned(db: DB, table: str, row_id: str, event: dict) -> dict | None:
    if table not in ("phases", "form_fields", "criteria", "prizes", "tracks", "problem_statements"):
        raise ValueError("bad table")
    return db.one(f"SELECT * FROM {table} WHERE id = ? AND event_id = ?", (row_id, event["id"]))


def add_field(db: DB, event: dict, phase_id: str, *, label: str, ftype: str, help_: str = "", required: bool = False,
              options: list[str] | None = None, ai_use: str = "context", max_len: int = 0) -> dict:
    if ftype not in FIELD_TYPES:
        raise ValueError("Unknown question type")
    if ai_use not in AI_USES:
        ai_use = "context"
    if phase_id and not owned(db, "phases", phase_id, event):
        raise ValueError("Unknown round")
    key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40] or "question"
    taken = {f["key"] for f in db.all("SELECT key FROM form_fields WHERE event_id = ?", (event["id"],))}
    base, n = key, 2
    while key in taken:
        key, n = f"{base}_{n}", n + 1
    pos = db.value("SELECT COALESCE(MAX(position), -1) + 1 AS n FROM form_fields WHERE event_id = ? AND phase_id = ?",
                   (event["id"], phase_id), 0)
    opts = [o.strip()[:60] for o in (options or []) if o.strip()][:40]
    return _insert_field(db, event, phase_id, (key, label.strip()[:200], help_.strip()[:300], ftype, 1 if required else 0,
                                               max(0, int(max_len or 0)), opts, ai_use), pos)


def move_field(db: DB, event: dict, field_id: str, direction: int) -> None:
    f = owned(db, "form_fields", field_id, event)
    if not f:
        return
    rows = db.all("SELECT id, position FROM form_fields WHERE event_id = ? AND phase_id = ? ORDER BY position",
                  (event["id"], f["phase_id"]))
    ids = [r["id"] for r in rows]
    i = ids.index(field_id)
    j = i + (1 if direction > 0 else -1)
    if 0 <= j < len(ids):
        ids[i], ids[j] = ids[j], ids[i]
        for pos, rid in enumerate(ids):
            db.update("form_fields", {"id": rid}, {"position": pos})


def delete_row(db: DB, table: str, row_id: str, event: dict) -> bool:
    if not owned(db, table, row_id, event):
        return False
    if table == "phases":
        db.run("DELETE FROM form_fields WHERE phase_id = ? AND event_id = ?", (row_id, event["id"]))
    if table == "tracks":
        db.run("UPDATE problem_statements SET track_id = '' WHERE track_id = ? AND event_id = ?", (row_id, event["id"]))
    db.run(f"DELETE FROM {table} WHERE id = ? AND event_id = ?", (row_id, event["id"]))
    return True


def to_iso_local(value: str) -> str:
    """'2026-11-28T09:00' from a datetime-local field, kept as written (in the event's time zone). '' if invalid."""
    value = (value or "").strip()
    try:
        datetime.strptime(value[:16], "%Y-%m-%dT%H:%M")
        return value[:16]
    except ValueError:
        return ""


def hours_between(start: str, end: str) -> float:
    try:
        a, b = datetime.strptime(start[:16], "%Y-%m-%dT%H:%M"), datetime.strptime(end[:16], "%Y-%m-%dT%H:%M")
        return max(1.0, (b - a).total_seconds() / 3600)
    except ValueError:
        return 24.0


# ---------------------------------------------------------------- 11 Dec (audit BUG-016): a deadline extension on the day
def extend_deadline(db: DB, event: dict, phase: dict, new_local: str, by_email: str) -> str:
    """Move a round's deadline later, while it hasn't passed yet (once it passes, each team's code is frozen at it).
    The final round also moves the hackathon's end. Returns a problem or ''."""
    from . import clock
    tzn = event.get("timezone") or "Asia/Kolkata"
    new_local = (new_local or "").strip()[:16]
    if event["status"] not in ("ready", "live"):
        return "Deadlines can only move before judging starts."
    if not clock.to_utc(new_local, tzn):
        return "Please give the new deadline as a date and time."
    if not phase.get("deadline"):
        return "This round has no deadline to extend."
    if clock.passed(phase["deadline"], tzn):
        return "This deadline has already passed, so the teams' code is frozen at it. It can't be extended now."
    if new_local <= phase["deadline"][:16]:
        return "An extension must be later than the current deadline."
    if clock.to_utc(new_local, tzn) - clock.to_utc(phase["deadline"], tzn) > timedelta(hours=48):
        return "An extension can be at most 48 hours."
    db.update("phases", {"id": phase["id"]}, {"deadline": new_local})
    if (event.get("ends_at") or "")[:16] <= phase["deadline"][:16]:            # the last round: the hackathon ends later too
        db.update("events", {"id": event["id"]}, {"ends_at": new_local, "updated_at": now()})
    db.audit("deadline_extended", by_email, org_id=event["org_id"], event_id=event["id"], round=phase["name"],
             old=phase["deadline"], new=new_local)
    return ""
