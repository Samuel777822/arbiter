"""Deleting on a formal request (a legal duty, never routine cleanup). Removes every row that belongs to an event or an
organization, and the files on disk. Only the audit note of the deletion itself remains."""
from __future__ import annotations

import shutil

from . import files, teams as tm
from .db import DB

TEAM_TABLES = ["answers", "attachments", "submissions", "commits", "facts", "judge_scores", "awards", "shortlist", "team_members"]


def event(db: DB, event_id: str) -> None:
    teams = [t["id"] for t in db.all("SELECT id FROM teams WHERE event_id = ?", (event_id,))]
    for team_id in teams:
        db.run("DELETE FROM answers WHERE submission_id IN (SELECT id FROM submissions WHERE team_id = ?)", (team_id,))
        db.run("DELETE FROM checks WHERE report_id IN (SELECT id FROM reports WHERE team_id = ?)", (team_id,))
        for table in ("attachments", "submissions", "commits", "facts", "reports", "team_members"):
            db.run(f"DELETE FROM {table} WHERE team_id = ?", (team_id,))
    for table in ("judge_scores", "awards", "shortlist", "ranking", "rank_moves", "jobs", "agent_runs", "announcements", "form_fields", "phases", "criteria",
                  "prizes", "problem_statements", "tracks", "event_judges", "quotes", "outbox"):
        db.run(f"DELETE FROM {table} WHERE event_id = ?", (event_id,))
    db.run("DELETE FROM payments WHERE event_id = ?", (event_id,))
    db.run("DELETE FROM reviews WHERE event_id = ?", (event_id,))
    db.run("DELETE FROM teams WHERE event_id = ?", (event_id,))
    db.run("DELETE FROM audit_log WHERE event_id = ?", (event_id,))
    db.run("DELETE FROM events WHERE id = ?", (event_id,))
    files.delete_event(db, event_id)
    shutil.rmtree(tm.upload_root() / event_id, ignore_errors=True)      # files saved on disk before they moved to the database


def organization(db: DB, org_id: str) -> None:
    for e in db.all("SELECT id FROM events WHERE org_id = ?", (org_id,)):
        event(db, e["id"])
    for table in ("org_members", "org_judges", "org_invites"):
        db.run(f"DELETE FROM {table} WHERE org_id = ?", (org_id,))
    db.run("DELETE FROM outbox WHERE org_id = ?", (org_id,))
    db.run("DELETE FROM payments WHERE org_id = ?", (org_id,))
    db.run("DELETE FROM audit_log WHERE org_id = ?", (org_id,))
    db.run("DELETE FROM organizations WHERE id = ?", (org_id,))
