"""The leaderboard (28 Nov): a countdown while the hackathon runs, then the final order with a podium, only once the
organizer has published the judges' final decision. No ranking is ever shown before that: Arbiter's order is a recommendation
the judges may change, so showing it early would mislead. The final order is the judges' order, the same one the results use."""
from __future__ import annotations

import json
from . import clock, ranking
from .db import DB

def settings(event: dict) -> dict:
    try:
        conf = json.loads(event.get("settings") or "{}").get("board") or {}
    except ValueError:
        conf = {}
    return {"after": conf.get("after", "full"),               # full | winners
            "public": conf.get("public", True)}               # after the results, anyone can open it


def awards_by_team(db: DB, event: dict) -> dict:
    out: dict = {}
    for a in db.all("SELECT a.team_id, a.label FROM awards a LEFT JOIN prizes p ON p.id = a.prize_id WHERE a.event_id = ? "
                    "ORDER BY COALESCE(p.position, 9999), a.created_at", (event["id"],)):           # in the organizer's prize order
        out.setdefault(a["team_id"], []).append(a["label"])
    return out


def _rows(db: DB, event: dict) -> list[dict]:
    got = awards_by_team(db, event)
    return [{"rank": r["rank"], "team_id": r["team"]["id"], "slug": r["team"]["slug"], "event_slug": event["slug"], "team": r["team"]["name"],
             "project": r["team"]["project_name"] or r["team"]["name"], "tagline": r["team"]["tagline"] or "",
             "public": bool(r["team"]["gallery_visible"]), "awards": got.get(r["team"]["id"], [])}
            for r in ranking.order(db, event)]


def final(db: DB, event: dict) -> dict:
    rows = _rows(db, event)
    podium = rows[:3]
    return {"rows": rows, "podium": podium, "total": len(rows)}


def entrants(db: DB, event: dict) -> list[dict]:
    """Before the results: every team in alphabetical order, with what it built and whether it is in. Never a rank or a score."""
    rows = db.all("SELECT t.*, (SELECT COUNT(*) FROM team_members m WHERE m.team_id = t.id) AS members, "
                  "(SELECT COUNT(*) FROM submissions s WHERE s.team_id = t.id AND s.status = 'submitted') AS subs "
                  "FROM teams t WHERE t.event_id = ? AND t.status = 'active'", (event["id"],))
    return sorted(({"name": r["name"], "project": r["project_name"] or r["name"], "tagline": r["tagline"] or r["own_idea"] or "",
                    "members": r["members"], "submitted": bool(r["subs"]), "has_code": bool(r["repo_url"])} for r in rows),
                  key=lambda r: r["project"].lower())


def stats(db: DB, event: dict) -> dict:
    teams = db.value("SELECT COUNT(*) AS n FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],), 0)
    people = db.value("SELECT COUNT(*) AS n FROM team_members m JOIN teams t ON t.id = m.team_id WHERE t.event_id = ? AND t.status = 'active'",
                      (event["id"],), 0)
    submitted = db.value("SELECT COUNT(DISTINCT s.team_id) AS n FROM submissions s JOIN teams t ON t.id = s.team_id "
                         "WHERE t.event_id = ? AND s.status = 'submitted'", (event["id"],), 0)
    deadline = clock.to_utc(event.get("ends_at") or "", event.get("timezone") or "Asia/Kolkata")
    added = db.value("SELECT COUNT(*) AS n FROM teams t WHERE t.event_id = ? AND t.status = 'active' AND NOT EXISTS "
                     "(SELECT 1 FROM team_members m WHERE m.team_id = t.id)", (event["id"],), 0)
    return {"teams": teams, "people": people, "submitted": submitted, "added": added,
            "deadline": deadline.isoformat(timespec="seconds") if deadline else ""}
