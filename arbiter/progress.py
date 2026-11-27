"""The live judging progress board: one row per team with its steps (reading code → build & tests → live site → report →
ranking → deep review → done), overall counts, an estimated time to finish from measured step times, and the AI spend.

Shown to founders, organizers and judges (judges never see money). Pure reads: it never changes anything."""
from __future__ import annotations

import json
import math
import os
from statistics import median

from .db import DB

STEPS = [("code", "Reading code"), ("build", "Build & tests"), ("site", "Live site"), ("report", "Report"),
         ("rank", "Ranking"), ("deep", "Deep review"), ("done", "Done")]
STEP_OF_JOB = {"facts": "code", "build": "build", "build_poll": "build", "vision": "site", "review": "report", "deep": "deep"}
DOING = {"code": "Reading the code and the commits", "build": "Building and testing on a clean machine", "site": "Opening the live site",
         "report": "Writing the report", "rank": "Ranking every team", "deep": "The deep review", "done": "Finished"}
# Seconds a step takes when nothing has been measured yet, from the 23 Nov live test (Haiku screenshots 13 s, DeepSeek report
# 27 s, Sonnet deep review 63-82 s, GitHub checks 69-198 s), rounded up. Build is GitHub's own time, not a worker's.
DEFAULT_SECONDS = {"facts": 15, "build": 120, "vision": 15, "review": 40, "rank": 40, "deep": 85}
GITHUB_AT_ONCE = 20                    # GitHub Actions runs at most 20 checks at once on our plan


def workers() -> int:
    try:
        return max(1, int(os.getenv("ARBITER_WORKERS", "10")))
    except ValueError:
        return 10


def plain_error(text: str) -> str:
    """The first line of a job's error, said plainly for organizers and judges."""
    first = (text or "").split("\n")[0]
    low = first.lower()
    if "repository is empty" in low or "error 409" in low:
        return "The repository is empty: nothing has been pushed to it."
    if "not found" in low and ("repository" in low or "404" in low):
        return "The repository could not be opened (it may be private or deleted)."
    if "no valid github repository" in low:
        return "The team gave no valid GitHub repository."
    if "aiunavailable" in low or "openrouter" in low or "http 5" in low:
        return "The AI service did not answer; Arbiter will try again."
    if "timeout" in low or "timed out" in low:
        return "It took too long; Arbiter will try again."
    if "rate limit" in low or "403" in low:
        return "GitHub asked us to slow down; Arbiter will try again."
    return "Something went wrong: " + first.split(": ", 1)[-1][:140]


def measured_seconds(db: DB) -> dict[str, float]:
    """The median time each kind of step took, from the last 300 finished jobs (any event), else the defaults."""
    rows = db.all("SELECT kind, started_at, finished_at FROM jobs WHERE status = 'done' AND started_at != '' AND finished_at != '' "
                  "ORDER BY finished_at DESC LIMIT 300")
    got: dict[str, list[float]] = {}
    from datetime import datetime
    for r in rows:
        try:
            s = (datetime.fromisoformat(r["finished_at"]) - datetime.fromisoformat(r["started_at"])).total_seconds()
        except ValueError:
            continue
        if s >= 0:
            got.setdefault(r["kind"], []).append(s)
    out = dict(DEFAULT_SECONDS)
    for kind, values in got.items():
        if kind in out and len(values) >= 3:
            out[kind] = max(1.0, median(values))
    return out


def board(db: DB, event: dict) -> dict:
    eid = event["id"]
    settings = json.loads(event.get("settings") or "{}")
    teams = db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active' ORDER BY name", (eid,))
    jobs = db.all("SELECT * FROM jobs WHERE event_id = ? ORDER BY created_at", (eid,))
    by_team: dict[str, dict[str, dict]] = {}
    event_jobs: dict[str, dict] = {}
    for j in jobs:
        if j["team_id"]:
            by_team.setdefault(j["team_id"], {})[j["kind"]] = j                 # the latest of each kind
        else:
            event_jobs[j["kind"]] = j
    facts = {(f["team_id"], f["kind"]): f for f in db.all(
        "SELECT f.team_id, f.kind, f.data FROM facts f JOIN teams t ON t.id = f.team_id WHERE t.event_id = ? AND f.kind IN ('repo', 'build', 'browser')",
        (eid,))}
    reports = {(r["team_id"], r["kind"]) for r in db.all(
        "SELECT DISTINCT r.team_id, r.kind FROM reports r JOIN teams t ON t.id = r.team_id WHERE t.event_id = ?", (eid,))}
    ranked = {r["team_id"]: r for r in db.all("SELECT team_id, deep, ai_rank FROM ranking WHERE event_id = ?", (eid,))}
    judging = event["status"] in ("judging", "results", "closed")
    finished = bool(settings.get("reports_ready"))
    rank_job = event_jobs.get("rank") or event_jobs.get("shortlist")

    rows = []
    for t in teams:
        tj = by_team.get(t["id"], {})
        st: dict[str, str] = {}
        why: dict[str, str] = {}

        def state(step, done, kinds, skipped=False, skip_why=""):
            js = [tj[k] for k in kinds if k in tj]
            if any(j["status"] == "failed" for j in js):                       # stays red even after the fallback report
                st[step] = "failed"
                why[step] = plain_error(next(j["last_error"] for j in js if j["status"] == "failed"))
            elif done:
                st[step] = "done"
            elif skipped:
                st[step], why[step] = "skipped", skip_why
            elif any(j["status"] == "running" for j in js):
                st[step] = "active"
            elif any(j["status"] == "queued" and j["attempts"] for j in js):
                st[step], why[step] = "active", "Trying again: " + plain_error(next(j["last_error"] for j in js if j["status"] == "queued" and j["attempts"]))
            elif js:
                st[step] = "queued"
            else:
                st[step] = "waiting"

        has_report = (t["id"], "base") in reports
        build = json.loads(facts[(t["id"], "build")]["data"]) if (t["id"], "build") in facts else None
        browser = json.loads(facts[(t["id"], "browser")]["data"]) if (t["id"], "browser") in facts else None
        no_repo = not t["repo_url"]
        state("code", (t["id"], "repo") in facts or has_report, ["facts"], no_repo, "No repository was given.")
        state("build", build is not None or has_report, ["build", "build_poll"], no_repo, "No code to build.")
        if st["build"] == "done" and build is not None and not build.get("ran"):
            st["build"], why["build"] = "skipped", build.get("why", "Not run.")
        site_done = bool(browser and browser.get("seen")) or (has_report and bool(browser))
        site_skip = no_repo or ("vision" not in tj and ((has_report and not site_done)
                                                       or (browser is not None and not browser.get("screens"))))
        state("site", site_done, ["vision"], site_skip, "No live site to open." if not t["live_url"] else "No screenshots came back.")
        state("report", has_report, ["review"])
        g = ranked.get(t["id"])
        if g:
            st["rank"] = "done"
        elif rank_job and rank_job["status"] == "running":
            st["rank"] = "active"
        elif rank_job and rank_job["status"] == "failed":
            st["rank"], why["rank"] = "failed", plain_error(rank_job["last_error"])
        else:
            st["rank"] = "waiting"
        if g and not g["deep"]:
            st["deep"], why["deep"] = "skipped", "Not in the top for a deep review."
        else:
            state("deep", (t["id"], "deep") in reports, ["deep"])
        st["done"] = "done" if finished or (g and st["deep"] in ("done", "skipped")) else "waiting"
        current = next((k for k, _ in STEPS if st[k] not in ("done", "skipped")), "done")
        failed = [k for k, _ in STEPS if st[k] == "failed"]
        status = "failed" if failed else ("done" if current == "done" else ("active" if st[current] == "active" else "waiting"))
        line = why.get(failed[0]) if failed else (DOING[current] + ("…" if status == "active" else "") if status != "waiting"
                                                   else ("Waiting for its turn" if judging else "Waiting for the deadline"))
        if status == "active" and why.get(current):
            line = why[current]
        rows.append({"team": t, "steps": [(k, label, st[k], why.get(k, "")) for k, label in STEPS], "current": current,
                     "status": status, "line": line, "rank": (g or {}).get("ai_rank")})

    order = {"failed": 0, "active": 1, "waiting": 2, "done": 3}
    rows.sort(key=lambda r: (order[r["status"]], r["rank"] or 10**6, (r["team"]["project_name"] or r["team"]["name"]).lower()))
    units = sum(1 for r in rows for s in r["steps"] if s[2] in ("done", "skipped"))
    total_units = len(rows) * len(STEPS) or 1
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in order}
    at_step = {k: sum(1 for r in rows if r["current"] == k and r["status"] != "done") for k, _ in STEPS}
    eta = estimate(db, event, rows) if judging and not finished else None
    return {"rows": rows, "steps": STEPS, "percent": 100 if finished else min(99, round(100 * units / total_units)) if judging else 0,
            "counts": counts, "at_step": at_step, "eta": eta, "finished": finished, "judging": judging, "teams": len(rows),
            "spent_paise": db.value("SELECT ai_spent_paise AS n FROM events WHERE id = ?", (eid,), 0) or 0,
            "budget_paise": event.get("ai_budget_paise") or 0, "workers": workers()}


def estimate(db: DB, event: dict, rows: list[dict]) -> dict:
    """Minutes left: the workers' remaining work shared across the workers running at once, GitHub's checks in waves of 20,
    then the ranking (the groups of 25 at once, then the merge) and the deep reviews. 'At most' adds half again for
    retries and slow answers."""
    sec = measured_seconds(db)
    w = workers()
    work = 0.0
    builds_left = 0
    for r in rows:
        st = {k: s for k, _l, s, _w in r["steps"]}
        if st["code"] not in ("done", "skipped", "failed"):
            work += sec["facts"]
        if st["build"] not in ("done", "skipped", "failed"):
            builds_left += 1
        if st["site"] not in ("done", "skipped", "failed"):
            work += sec["vision"]
        if st["report"] not in ("done", "failed"):
            work += sec["review"]
    ranked = all(s == "done" for r in rows for k, _l, s, _w in r["steps"] if k == "rank")
    rank = 0.0 if ranked else sec["rank"] * (2 if len(rows) > 25 else 1)          # the groups run at once, then the merge
    from . import engine
    deep_left = sum(1 for r in rows if dict((k, s) for k, _l, s, _w in r["steps"])["deep"] not in ("done", "skipped", "failed"))
    if not ranked:
        deep_left = engine.shortlist_size(db, event, max(1, sum(1 for r in rows if r["team"]["repo_url"])))
    build_wall = math.ceil(builds_left / GITHUB_AT_ONCE) * sec["build"]
    seconds = max(work / w, build_wall + sec["vision"] + sec["review"] if builds_left else 0) + rank + math.ceil(deep_left / w) * sec["deep"]
    minutes = max(1, math.ceil(seconds / 60))
    most = max(minutes + 2, math.ceil(minutes * 1.5 / 5) * 5)
    return {"minutes": minutes, "at_most": most, "text": "about " + say_minutes(minutes), "most_text": "at most " + say_minutes(most)}


def say_minutes(minutes: int) -> str:
    if minutes < 2:
        return "a minute"
    if minutes < 60:
        return f"{minutes} minutes"
    h, m = divmod(minutes, 60)
    return f"{h} hour{'s' if h > 1 else ''}" + (f" {m} minutes" if m >= 5 else "")
