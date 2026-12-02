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
GITHUB_AT_ONCE = 18                    # GitHub runs in flight (engine.max_builds); each checks engine.teams_per_check() teams
# 1 Dec: what a waiting team is waiting FOR, so nobody wonders ("waiting for its turn" said nothing)
WAITING = {"code": "Waiting to be read", "build": "Waiting for a free test computer at GitHub", "site": "Waiting to open its live site",
           "report": "Waiting for its report to be written", "rank": "Report ready · waiting for every team to be ranked",
           "deep": "Waiting for its closer look", "done": "Ready"}
PLAIN = {"code": "Reading the code", "build": "Testing it on a clean computer", "site": "Opening the live site",
         "report": "Writing the report", "rank": "Ranking all the teams", "deep": "A closer look (top teams)",
         "done": "Ready for the judges"}


def workers() -> int:
    try:
        return max(1, int(os.getenv("ARBITER_WORKERS", "20")))
    except ValueError:
        return 20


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
                                                   else (WAITING[current] if judging else "Waiting for judging to start"))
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
    from . import engine as _eng
    lanes = _eng.max_builds() * _eng.teams_per_check()                             # 2 Dec: each GitHub run checks several teams
    build_wall = math.ceil(builds_left / lanes) * sec["build"]
    # 27 Nov: a step waiting to be tried again (after a failure) holds the ranking back until then; count that wait
    from datetime import datetime, timezone
    from . import clock
    now = clock.utcnow()
    retry_wait = 0.0
    why: dict[str, int] = {}                        # 1 Dec: say WHY the countdown grew, in plain words, with how many teams
    for j in db.all("SELECT run_at, kind, last_error FROM jobs WHERE event_id = ? AND status = 'queued' AND attempts > 0", (event["id"],)):
        reason = plain_error(j["last_error"]).replace("; Arbiter will try again", "").rstrip(".")
        why[reason] = why.get(reason, 0) + 1
        try:
            due = datetime.fromisoformat(j["run_at"].replace("Z", "+00:00"))
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            retry_wait = max(retry_wait, (due - now).total_seconds() + sec.get(j["kind"], 30))
        except (ValueError, AttributeError):
            pass
    seconds = max(work / w, build_wall + sec["vision"] + sec["review"] if builds_left else 0, retry_wait) + rank + math.ceil(deep_left / w) * sec["deep"]
    in_flight = engine.builds_in_flight(db)
    if builds_left > engine.max_builds() * engine.teams_per_check() and in_flight >= engine.max_builds():
        ahead = builds_left - in_flight * engine.teams_per_check()
        why[f"{ahead} team{'s' if ahead != 1 else ''} waiting for a free test computer at GitHub ({engine.max_builds() * engine.teams_per_check()} checked at once)"] = 0
    failed = sum(1 for r in rows if r["status"] == "failed")
    if failed:
        why[f"{failed} team{'s' if failed != 1 else ''} hit a problem; each still gets a report from what Arbiter could see"] = 0
    minutes = max(1, math.ceil(seconds / 60))
    most = max(minutes + 2, math.ceil(minutes * 1.5 / 5) * 5)
    return {"minutes": minutes, "at_most": most, "seconds": int(seconds), "text": "about " + say_minutes(minutes),
            "most_text": "at most " + say_minutes(most), "retrying": retry_wait > 0,
            "why": [(f"{k} ({n} team{'s' if n != 1 else ''})" if n else k) for k, n in why.items()]}


def say_minutes(minutes: int) -> str:
    if minutes < 2:
        return "a minute"
    if minutes < 60:
        return f"{minutes} minutes"
    h, m = divmod(minutes, 60)
    return f"{h} hour{'s' if h > 1 else ''}" + (f" {m} minutes" if m >= 5 else "")


def people(db: DB, event: dict) -> dict:
    """What organizers and judges want to know at a glance: who is taking part."""
    eid = event["id"]
    return {"teams": db.value("SELECT COUNT(*) AS n FROM teams WHERE event_id = ? AND status = 'active'", (eid,), 0),
            "students": db.value("SELECT COUNT(DISTINCT m.user_id) AS n FROM team_members m JOIN teams t ON t.id = m.team_id "
                                 "WHERE t.event_id = ?", (eid,), 0),
            "projects": db.value("SELECT COUNT(*) AS n FROM teams WHERE event_id = ? AND status = 'active' AND repo_url != ''", (eid,), 0),
            "live_sites": db.value("SELECT COUNT(*) AS n FROM teams WHERE event_id = ? AND status = 'active' AND live_url != ''", (eid,), 0),
            "judges": db.value("SELECT COUNT(*) AS n FROM event_judges WHERE event_id = ?", (eid,), 0),
            "added": db.value("SELECT COUNT(*) AS n FROM teams t WHERE t.event_id = ? AND t.status = 'active' AND NOT EXISTS "
                              "(SELECT 1 FROM team_members m WHERE m.team_id = t.id)", (eid,), 0)}


def started_at(db: DB, event: dict) -> str:
    """When judging started (UTC ISO), or ''."""
    return db.value("SELECT created_at AS n FROM audit_log WHERE event_id = ? AND action = 'judging_started' ORDER BY created_at",
                    (event["id"],), "") or ""


def founder_details(db: DB, event: dict) -> dict:
    """Founders see everything: for each team every step (tries, start, time taken, the full error) and every AI call (model,
    tokens, seconds, rupees); for the event the calls, failures and every open problem."""
    from datetime import datetime

    def secs(a, b):
        try:
            return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds())
        except (ValueError, TypeError):
            return None
    eid = event["id"]
    out: dict = {"teams": {}, "problems": []}
    names = {t["id"]: (t["project_name"] or t["name"]) for t in db.all("SELECT id, name, project_name FROM teams WHERE event_id = ?", (eid,))}
    for j in db.all("SELECT * FROM jobs WHERE event_id = ? ORDER BY created_at", (eid,)):
        row = {"kind": j["kind"], "status": j["status"], "tries": j["attempts"], "started": (j.get("started_at") or "")[11:19],
               "took": secs(j.get("started_at") or "", j["finished_at"]) if j["finished_at"] else None,
               "error": (j["last_error"] or "").split("\n")[0][:400], "next_try": j["run_at"][11:19] if j["status"] == "queued" and j["attempts"] else ""}
        out["teams"].setdefault(j["team_id"] or "_event", {"jobs": [], "calls": [], "rupees": 0.0})["jobs"].append(row)
        if j["status"] == "failed" or (j["status"] == "queued" and j["attempts"]):
            out["problems"].append({**row, "team": names.get(j["team_id"], "All teams")})
    calls = failed = 0
    for r in db.all("SELECT * FROM agent_runs WHERE event_id = ? ORDER BY started_at", (eid,)):
        calls += 1
        failed += r["status"] not in ("ok", "running")
        rupees = (r["cost_paise"] or 0) / 100
        t = out["teams"].setdefault(r["team_id"] or "_event", {"jobs": [], "calls": [], "rupees": 0.0})
        t["calls"].append({"step": r["step"], "model": r["model"].split("/")[-1], "status": r["status"], "tokens_in": r["tokens_in"],
                           "tokens_out": r["tokens_out"], "secs": secs(r["started_at"], r["finished_at"]) if r["finished_at"] else None,
                           "rupees": rupees, "error": (r["error"] or "")[:200], "at": r["started_at"][11:19]})
        t["rupees"] += rupees
    out["calls"], out["failed_calls"] = calls, failed
    return out


def submissions(db: DB, event: dict) -> dict:
    """1 Dec (boss): what an organizer needs before pressing Start judging. Every team at the deadline: submitted on time,
    changed its code after the deadline (Arbiter keeps watching commits until judging starts), or not submitted."""
    from datetime import datetime
    from . import clock, engine
    tzn = event.get("timezone") or "Asia/Kolkata"
    tz = clock.tz(tzn)
    phase = engine.final_phase(db, event)
    deadline = (phase or {}).get("deadline") or event.get("ends_at") or ""
    end = clock.to_utc(deadline, tzn) if deadline else None
    now = clock.utcnow()

    def local(raw):
        try:
            d = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=tz)

    def say(d):
        return d.astimezone(tz).strftime("%a %d %b, %I:%M %p").replace(" 0", " ").replace("AM", "am").replace("PM", "pm") if d else ""

    teams = db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active' ORDER BY LOWER(COALESCE(NULLIF(project_name, ''), name))",
                   (event["id"],))
    subs = {r["team_id"]: r for r in db.all("SELECT * FROM submissions WHERE phase_id = ?", ((phase or {}).get("id", ""),))}
    commits: dict[str, list] = {}
    for c in db.all("SELECT c.team_id, c.committed_at, c.after_deadline FROM commits c JOIN teams t ON t.id = c.team_id "
                    "WHERE t.event_id = ?", (event["id"],)):
        commits.setdefault(c["team_id"], []).append(c)
    rows = []
    for t in teams:
        sub, cs = subs.get(t["id"]), commits.get(t["id"], [])
        times = [x for x in (local(c["committed_at"]) for c in cs) if x]
        last = max(times) if times else None
        late_n = sum(1 for c in cs if c["after_deadline"]) or (sum(1 for x in times if end and x > end) if end else 0)
        sent = local(sub["submitted_at"]) if sub and sub["submitted_at"] else None
        submitted = bool(sub and sub["status"] == "submitted") and bool(t["repo_url"])
        if not submitted:
            kind = "missing"
            line = ("Gave a repository but has not pressed Submit" if t["repo_url"] else "No repository given yet")
        elif late_n or (sent and end and sent > end):
            kind = "late"
            line = (f"{late_n} change{'s' if late_n != 1 else ''} after the deadline" if late_n else "Submitted after the deadline") + \
                   (f" · last at {say(last)}" if last else "")
        else:
            kind = "on_time"
            line = "Submitted" + (f" · last change {say(last)}" if last else "")
        rows.append({"team": t, "kind": kind, "line": line, "late": late_n})
    counts = {k: sum(1 for r in rows if r["kind"] == k) for k in ("on_time", "late", "missing")}
    counts["all"] = len(rows)
    mins = int((now - end).total_seconds() // 60) if end else None
    return {"rows": sorted(rows, key=lambda r: {"late": 0, "missing": 1, "on_time": 2}[r["kind"]]), "counts": counts,
            "deadline": say(end) if end else "", "passed": bool(end and now >= end),
            "since": say_minutes(abs(mins)) if mins is not None else "", "mins": mins,
            "eta": say_minutes(max(10, min(25, 8 + len(rows) // 12)))}
