"""The founders' run report for one hackathon: what the AI did, for whom, how long it took and what it cost, next to what
the organizer pays. Built only from what Arbiter already records (agent_runs, jobs, reports, the audit log)."""
from __future__ import annotations

import statistics
from datetime import datetime

from .db import DB

STEP_WORDS = {"review": "Report on a team (reading the code)", "vision": "Looking at the live site (screenshots)",
              "rank": "Ranking every team", "shortlist": "Ranking every team", "deep": "Deep review of a top team",
              "watch": "Reading new commits during the event", "questions": "Questions for judges", "quote": "Pricing"}


def _t(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _secs(a: str, b: str) -> float | None:
    s, e = _t(a), _t(b)
    return (e - s).total_seconds() if s and e else None


def build(db: DB, event: dict) -> dict:
    eid = event["id"]
    teams = {t["id"]: t for t in db.all("SELECT id, name, project_name, repo_url FROM teams WHERE event_id = ?", (eid,))}
    runs = db.all("SELECT * FROM agent_runs WHERE event_id = ? ORDER BY started_at", (eid,))
    for r in runs:
        r["seconds"] = _secs(r["started_at"], r["finished_at"])
        r["team"] = (teams.get(r["team_id"]) or {}).get("name", "all teams" if not r["team_id"] else "?")
        r["rupees"] = (r["cost_paise"] or 0) / 100
    steps = {}
    for r in runs:
        s = steps.setdefault(r["step"], {"step": r["step"], "what": STEP_WORDS.get(r["step"], r["step"]), "calls": 0, "failed": 0,
                                         "tokens_in": 0, "tokens_out": 0, "rupees": 0.0, "secs": [], "models": set()})
        s["calls"] += 1
        s["failed"] += r["status"] != "ok"
        s["tokens_in"] += r["tokens_in"] or 0
        s["tokens_out"] += r["tokens_out"] or 0
        s["rupees"] += r["rupees"]
        s["models"].add(r["model"])
        if r["seconds"] is not None:
            s["secs"].append(r["seconds"])
    for s in steps.values():
        s["median_s"] = round(statistics.median(s["secs"]), 1) if s["secs"] else None
        s["max_s"] = round(max(s["secs"]), 1) if s["secs"] else None
        s["models"] = ", ".join(sorted(m for m in s["models"] if m))
    per_team = {}
    for r in runs:
        if r["team_id"]:
            per_team[r["team_id"]] = per_team.get(r["team_id"], 0.0) + r["rupees"]
    reports = {r["team_id"]: r for r in db.all("SELECT team_id, kind, score FROM reports WHERE team_id IN "
                                                "(SELECT id FROM teams WHERE event_id = ?) ORDER BY version", (eid,))}
    deep = {r["team_id"] for r in db.all("SELECT DISTINCT team_id FROM reports WHERE kind = 'deep' AND team_id IN "
                                         "(SELECT id FROM teams WHERE event_id = ?)", (eid,))}
    team_rows = sorted(({"id": tid, "name": t["name"], "repo": t["repo_url"], "rupees": round(per_team.get(tid, 0.0), 2),
                         "score": (reports.get(tid) or {}).get("score"), "deep": tid in deep} for tid, t in teams.items()),
                       key=lambda x: -x["rupees"])
    jobs = db.all("SELECT kind, status, started_at, finished_at, created_at, last_error FROM jobs WHERE event_id = ?", (eid,))
    kinds = {}
    for j in jobs:
        k = kinds.setdefault(j["kind"], {"kind": j["kind"], "done": 0, "failed": 0, "secs": []})
        k["done"] += j["status"] == "done"
        k["failed"] += j["status"] == "failed"
        s = _secs(j["started_at"], j["finished_at"])
        if s is not None and s >= 0:
            k["secs"].append(s)
    for k in kinds.values():
        k["median_s"] = round(statistics.median(k["secs"]), 1) if k["secs"] else None
        k["max_s"] = round(max(k["secs"]), 1) if k["secs"] else None
    started = db.value("SELECT created_at FROM audit_log WHERE event_id = ? AND action = 'judging_started' ORDER BY created_at", (eid,))
    ended = max([j["finished_at"] for j in jobs if j["finished_at"]] or [""])
    wall = _secs(started or "", ended)
    spent = round(sum(r["rupees"] for r in runs), 2)
    price = (event.get("price_per_team_paise") or 0) / 100
    revenue = max(price * len(teams), (event.get("min_fee_paise") or 0) / 100) if price else 0
    return {"runs": runs, "steps": sorted(steps.values(), key=lambda s: -s["rupees"]), "teams": team_rows,
            "kinds": sorted(kinds.values(), key=lambda k: k["kind"]), "started": started or "", "ended": ended, "wall_s": wall,
            "spent": spent, "per_team": round(spent / len(teams), 2) if teams else 0, "team_count": len(teams), "deep_count": len(deep),
            "price": price, "revenue": round(revenue), "margin": round(revenue - spent) if revenue else None,
            "calls": len(runs), "failed_calls": sum(r["status"] != "ok" for r in runs)}


def csv_rows(report: dict) -> list[list]:
    rows = [["started_at", "finished_at", "seconds", "team", "step", "model", "tokens_in", "tokens_cached", "tokens_out",
             "cost_rupees", "status", "error"]]
    for r in report["runs"]:
        rows.append([r["started_at"], r["finished_at"], r["seconds"], r["team"], r["step"], r["model"], r["tokens_in"],
                     r["tokens_cached"], r["tokens_out"], r["rupees"], r["status"], (r["error"] or "")[:300]])
    return rows
