"""The writer: the report a judge actually reads (27 Nov).

The investigators (DeepSeek for every team, Sonnet for the top N) gather the facts and evidence. Their reports are precise
but terse. The writer, a cheap model chosen for clear writing, turns everything Arbiter found about one team into an
explanation a judge can read like a good teacher's note: what the project is, how someone uses it screen by screen, what
Arbiter checked and what that means, what the team did on GitHub and when, why each score is what it is, and what to ask.
It adds no new facts and never changes a score. Stored as facts kind 'story' (or 'story:<model key>' for founders' trials)."""
from __future__ import annotations

import json

from . import ai, engine, events as ev, prompts
from .db import DB

MODELS = {"haiku": "anthropic/claude-haiku-5.5", "deepseek": "deepseek/deepseek-v4.1-flash", "gemini": "google/gemini-3.8-flash"}
MAX_TOKENS = 16_000
GLANCE = ["Does it work?", "Built during the event?", "Fits the brief?", "Quality of the build", "Do its claims hold up?",
          "Ready for real people?"]


def findings(db: DB, event: dict, team: dict) -> dict:
    """Everything Arbiter found about one team, as data for the writer."""
    rep = engine.latest_report(db, team["id"]) or {}
    setup = ev.load(db, event)
    commits = db.all("SELECT committed_at, author_login, message, additions, deletions, files_changed, before_start, after_deadline "
                     "FROM commits WHERE team_id = ? ORDER BY committed_at", (team["id"],))
    browser = {k: v for k, v in engine.get_facts(db, team["id"], "browser").items() if k not in ("text", "screens")}
    place = db.one("SELECT ai_rank, human_rank, deep, pick FROM ranking WHERE event_id = ? AND team_id = ?", (event["id"], team["id"])) or {}
    total = db.value("SELECT COUNT(*) AS n FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],), 0)
    return {
        "rulebook": prompts.rulebook(setup, team, ev.hours_between(event.get("starts_at", ""), event.get("ends_at", ""))),
        "place_in_arbiter_ranking": {"place": place.get("human_rank") or place.get("ai_rank"), "of_teams": total,
                                     "arbiter_top_pick": bool(place.get("pick")), "had_the_deep_review": bool(place.get("deep"))},
        "hackathon": {"name": event["name"], "starts": event.get("starts_at", ""), "ends": event.get("ends_at", ""),
                      "theme": event.get("tagline", ""), "winning_looks_like": event.get("winning_looks_like", "")},
        "criteria": [{"name": c["name"], "what_it_means": c.get("description", ""), "weight": c["weight"]} for c in setup["criteria"]],
        "team": {"name": team["name"], "project": team.get("project_name", ""), "tagline": team.get("tagline", ""),
                 "repository": team.get("repo_url", ""), "live_site": team.get("live_url", "")},
        "score_out_of_100": rep.get("score"),
        "report_kind": "deep review (the closest look)" if rep.get("kind") == "deep" else "first report",
        "report": rep.get("data") or {},
        "commits": [{"when": c["committed_at"], "who": c["author_login"], "message": (c["message"] or "")[:200],
                     "lines_added": c["additions"], "lines_removed": c["deletions"], "files_changed": c["files_changed"],
                     "before_the_start": bool(c["before_start"]), "after_the_deadline": bool(c["after_deadline"])}
                    for c in commits[:120]],
        "commit_summary": engine.get_facts(db, team["id"], "commits"),
        "build_and_tests": engine.get_facts(db, team["id"], "build"),
        "live_site_check": browser,
        "screens_seen": sorted((engine.get_facts(db, team["id"], "browser").get("screens") or {}).keys()),
    }


def write(db: DB, event: dict, team: dict, model_key: str = "") -> dict:
    """Write one team's story with the default writer (or a named one, for founders' trials) and store it."""
    data = findings(db, event, team)
    system, user = prompts.writer_prompt(data)
    models = [MODELS[model_key]] if model_key in MODELS else None
    out = ai.call(db, event=event, team_id=team["id"], step="write", role="writer", system=system, user=user,
                  max_tokens=MAX_TOKENS, models=models, demo=lambda: demo_story(data))
    story = {**out["data"], "model": out["model"], "cost_paise": out["cost_paise"]}
    engine.put_facts(db, team["id"], f"story:{model_key}" if model_key else "story", story)
    return story


def demo_story(data: dict) -> dict:
    r = data["report"]
    return {"verdict": r.get("plain_summary") or "Demo mode: no writer model was used.",
            "what_it_is": [r.get("what_it_does") or ""], "walkthrough": [{"title": f"Step {i + 1}", "text": s}
                                                                         for i, s in enumerate(r.get("how_it_works") or [])],
            "checks": [], "claims": [], "github": {"explainer": "", "story": [], "timeline": []},
            "scores": [{"criterion": c.get("name", ""), "score": c.get("score"), "explanation": c.get("reason", "")}
                       for c in r.get("criteria") or []],
            "strengths": r.get("strengths") or [], "concerns": r.get("weaknesses") or [],
            "questions": [{"category": "How it works", "level": "core", "ask": q, "why": "", "strong_answer": "", "weak_answer": ""}
                          for q in r.get("questions") or []], "glossary": [], "one_line": r.get("plain_summary", ""),
            "at_a_glance": [{"label": label, "answer": "Not checked", "tone": "unknown", "why": "Demo mode."} for label in GLANCE]}


def story_of(db: DB, team_id: str, model_key: str = "") -> dict:
    return engine.get_facts(db, team_id, f"story:{model_key}" if model_key else "story")


def job_write(db: DB, job: dict) -> None:
    event = db.one("SELECT * FROM events WHERE id = ?", (job["event_id"],))
    team = db.one("SELECT * FROM teams WHERE id = ?", (job["team_id"],))
    write(db, event, team, json.loads(job.get("payload") or "{}").get("model", ""))
