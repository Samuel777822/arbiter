"""Build a complete, judged demo hackathon on this laptop, from REAL public GitHub repositories, to try Arbiter or show it to
organizers. Teams' code is only read. Uses demo answers instead of AI unless OPENROUTER_API_KEY is set (then it really calls
the models and spends a little credit). Set ARBITER_GITHUB_TOKEN for GitHub's higher rate limit.

    python seed_demo.py            then open http://localhost:8800 and use the test sign-in with a founder email."""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

env = Path(__file__).with_name(".env")
if env.exists():
    for line in env.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())
os.environ.setdefault("ARBITER_DB_PATH", str(Path(__file__).with_name("arbiter.db")))
os.environ.setdefault("ARBITER_AI_DEMO", "1")

from arbiter import clock, engine, events as ev, people, teams as tm  # noqa: E402
from arbiter.db import DB, init_db, new_id, now  # noqa: E402

TEAMS = [
    ("Tech Gates", "Agent Daemon", "An AI on-call engineer that finds, fixes and proves bugs in your app.",
     "https://github.com/Samuel777822/incident-agent", "https://incident-agent-portal.onrender.com/"),
    ("Spoon Crew", "Spoon-Knife", "A tiny static page used to practise forking on GitHub.",
     "https://github.com/octocat/Spoon-Knife", ""),
    ("Late Owls", "Untitled", "We ran out of time to push our code.", "", ""),
]


def main():
    init_db()
    db = DB()
    founders = sorted(people.founder_emails()) or ["founder@example.com"]
    owner = people.sign_in(db, founders[0], "Demo organizer")
    name = "Demo Hackathon " + datetime.now().strftime("%d %b, %H.%M")
    org = db.one("SELECT * FROM organizations WHERE slug = 'demo-college'")
    if not org:
        org = people.request_organization(db, owner, name="Demo College", kind="college", city="Bengaluru")
        db.run("UPDATE organizations SET slug = 'demo-college' WHERE id = ?", (org["id"],))
        org = db.one("SELECT * FROM organizations WHERE id = ?", (org["id"],))
    people.set_org_status(db, org["id"], "approved", founders[0])
    for f in founders:
        user = people.sign_in(db, f)
        if not db.one("SELECT 1 AS x FROM org_members WHERE org_id = ? AND user_id = ?", (org["id"], user["id"])):
            db.insert("org_members", {"org_id": org["id"], "user_id": user["id"], "role": "admin", "added_by": owner["id"], "created_at": now()})
    local = lambda d: d.strftime("%Y-%m-%dT%H:%M")
    start, end = datetime.now() - timedelta(days=2), datetime.now() - timedelta(hours=1)
    event = people.create_event(db, org, owner, name=name)
    db.update("events", {"id": event["id"]}, {"tagline": "Build something real in 24 hours", "starts_at": local(start), "ends_at": local(end),
                                              "expected_teams_min": 3, "expected_teams_max": 3, "project_kinds": json.dumps(["web", "ai_ml"]),
                                              "winning_looks_like": "Something deployed that real people could use tomorrow.",
                                              "wants": json.dumps(["ranking", "judge_questions", "cheating_checks"]),
                                              "status": "ready", "max_deep_reviews": 2, "ai_budget_paise": 50_000})
    db.run("UPDATE phases SET deadline = ? WHERE event_id = ?", (local(end), event["id"]))
    event = db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
    for f in founders:
        people.add_org_judge(db, org, f, name="Founder judge", added_by=founders[0])
        people.assign_judge(db, org, event, f, owner)
    for i, (team_name, project, tagline, repo, live) in enumerate(TEAMS):
        lead = people.sign_in(db, f"lead{i}@demo.test", f"{team_name} lead")
        team = tm.create_team(db, event, lead, name=team_name)
        db.update("teams", {"id": team["id"]}, {"project_name": project, "tagline": tagline, "repo_url": repo, "live_url": live})
        phase = db.one("SELECT * FROM phases WHERE event_id = ?", (event["id"],))
        sub = tm.submission(db, team, phase)
        for fld in db.all("SELECT * FROM form_fields WHERE phase_id = ?", (phase["id"],)):
            value = {"elevator_pitch": tagline, "description": tagline + " Built during the demo hackathon.",
                     "tech_stack": json.dumps(["Python"] if i == 0 else ["HTML"])}.get(fld["key"], "")
            if value:
                db.insert("answers", {"submission_id": sub["id"], "field_id": fld["id"], "value": value, "updated_at": now()})
        db.update("submissions", {"id": sub["id"]}, {"status": "submitted", "submitted_at": now()})
    db.commit()
    print(f"Created {name}. Running the engine on real repositories (demo answers unless OPENROUTER_API_KEY is set)...")
    for round_ in range(200):
        engine.tick(db)
        done = engine.run_due(db)
        settings = json.loads(db.one("SELECT settings FROM events WHERE id = ?", (event["id"],))["settings"])
        if settings.get("reports_ready"):
            break
        if not done:
            clock.set_now(clock.utcnow() + timedelta(minutes=2))          # let delayed steps (retries, polls) come due
    clock.set_now(None)
    for r in db.all("SELECT t.name, j.kind, j.status, j.last_error FROM jobs j JOIN teams t ON t.id = j.team_id WHERE j.event_id = ? "
                    "AND j.status = 'failed'", (event["id"],)):
        print("  fallback:", r["name"], r["kind"], r["last_error"].split("\n")[0][:120])
    for t in db.all("SELECT t.name, r.score, r.kind FROM teams t LEFT JOIN reports r ON r.team_id = t.id WHERE t.event_id = ? "
                    "ORDER BY r.kind", (event["id"],)):
        print(f"  {t['name']}: {t['kind']} report, score {t['score']}")
    db.commit()
    db.close()
    print(f"Done. Judging room: /judge/{event['slug']} · organizer: /org/{org['slug']}/e/{event['slug']}/teams")


if __name__ == "__main__":
    sys.exit(main())
