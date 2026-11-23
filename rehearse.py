"""A full rehearsal of the live test, through the real pages, on a separate database (never arbiter.db):
an organizer registers with 3 judges, a founder approves and prices it, the organizer accepts and gets the join code,
two teams of students join with it (Bible Well with 3 people, Coffee Shop with 2), submit, the hackathon is ended
"now", and the engine runs on the real repositories: GitHub facts, the build/screenshot check on our runner, the reports
(real models if OPENROUTER_API_KEY is set, otherwise free demo reports), the shortlist and the deep reviews.

    .venv/Scripts/python rehearse.py            # uses rehearsal.db; prints what happened at every step
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
DB_FILE = HERE / "rehearsal.db"
REPORT_ONLY = "--report" in sys.argv                     # just print what the last rehearsal found
for suffix in ("", "-wal", "-shm") if not REPORT_ONLY else ():
    Path(str(DB_FILE) + suffix).unlink(missing_ok=True)
os.environ.update({"ARBITER_DB_PATH": str(DB_FILE), "ARBITER_UPLOADS": str(HERE / "rehearsal-uploads"),
                   "ARBITER_DEV_LOGIN": "1", "ARBITER_AI_DEMO": "1"})
env = HERE / ".env"
for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
    if "=" in line and not line.lstrip().startswith("#"):
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())
if not os.getenv("ARBITER_GITHUB_TOKEN"):
    out = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n", capture_output=True, text=True).stdout
    os.environ["ARBITER_GITHUB_TOKEN"] = next((l[9:] for l in out.splitlines() if l.startswith("password=")), "")

from arbiter import create_app, engine  # noqa: E402
from arbiter.db import DB, init_db  # noqa: E402

FOUNDER = os.environ["FOUNDER_EMAILS"].split(",")[0].strip()
ORGANIZER = "organizer@test-college.example"
JUDGES = [("Asha Rao", "judge1@test-college.example", "AI/ML"), ("Vikram Nair", "judge2@test-college.example", "web"),
          ("Meera Iyer", "judge3@test-college.example", "product")]
TEAMS = [
    {"name": "Bible Well", "repo": "https://github.com/Samuel777822/bible-well", "live": "https://bible-well-omega.vercel.app",
     "tagline": "Read the Bible daily, with an AI companion", "github": "Samuel777822",
     "idea": "A calm daily Bible reading app: pick a book and chapter, read it, and ask an AI companion questions about the passage.",
     "people": [("Sam A", "student1@test-college.example"), ("Riya B", "student2@test-college.example"), ("Kiran C", "student3@test-college.example")]},
    {"name": "Coffee Shop", "repo": "https://github.com/Samuel777822/cofee-shop", "live": "",
     "tagline": "A small coffee shop ordering API", "github": "Samuel777822",
     "idea": "A Python coffee shop backend: a catalog of drinks, a cart and a checkout.",
     "people": [("Arjun D", "student4@test-college.example"), ("Neha E", "student5@test-college.example")]},
]

app = create_app()
c = app.test_client()


def step(text):
    print(f"\n== {text}", flush=True)


def login(email, name=""):
    c.post("/logout", data={"csrf": csrf()})
    c.get("/login")
    r = c.post("/dev-login", data={"csrf": csrf(), "email": email, "name": name})
    assert r.status_code in (302, 303), r.status_code


def csrf():
    c.get("/healthz")
    with c.session_transaction() as s:
        if "csrf" not in s:
            c.get("/")
    with c.session_transaction() as s:
        return s.get("csrf", "")


def post(url, **data):
    r = c.post(url, data={"csrf": csrf(), **data})
    assert r.status_code in (200, 302, 303), (url, r.status_code, r.get_data(as_text=True)[:400])
    return r


def page(url, must=()):
    r = c.get(url)
    assert r.status_code == 200, (url, r.status_code)
    text = r.get_data(as_text=True)
    for m in must:
        assert m in text, (url, m)
    assert 'class="page-art' in text, (url, "no sketch")
    return text


init_db()
db = DB()

def rehearse():

    step("Organizer registers the organization with 3 judges")
    login(ORGANIZER, "Priya Organizer")
    page("/welcome", ["I'm organizing", "I'm a judge", "I'm a student"])
    post("/organizations", name="Test College Hackathon Club", kind="college", city="Bengaluru", phone="+91 90000 00000",
         judges="\n".join(f"{n}, {e}, {x}" for n, e, x in JUDGES))
    org = db.one("SELECT * FROM organizations WHERE name = ?", ("Test College Hackathon Club",))
    print("   organization:", org["slug"], org["status"], "| judges on its list:",
          db.value("SELECT COUNT(*) AS n FROM org_judges WHERE org_id = ?", (org["id"],)))

    step("Founder approves it")
    login(FOUNDER, "Founder")
    post(f"/founders/org/{org['id']}/status", status="approved")
    print("   status:", db.one("SELECT status FROM organizations WHERE id = ?", (org["id"],))["status"])

    step("Organizer creates the hackathon and sets it up")
    login(ORGANIZER, "Priya Organizer")
    page(f"/org/{org['slug']}", ["The next step is marked", "Your judges"])
    post(f"/org/{org['slug']}/events", name="Arbiter Test Hackathon")
    event = db.one("SELECT * FROM events WHERE org_id = ?", (org["id"],))
    base = f"/org/{org['slug']}/e/{event['slug']}/setup"
    post(f"{base}/basics", name="Arbiter Test Hackathon", tagline="Build something people use every day",
         description="An open-theme test hackathon to try Arbiter end to end.")
    post(f"{base}/format", format="online", audience="college", kinds="web", starts_at="2026-07-20T09:00", ends_at="2026-11-30T18:00",
         teams_min="2", teams_max="10", judges_count="3", pitch_minutes="5")
    post(f"{base}/expect", winning="A working app that real people would use, built during the event, explained honestly.",
         wants="ranking", payer="organizer")
    post(f"{base}/review", do="request_quote")
    event = db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
    print("   status:", event["status"], "| judges on it:", db.value("SELECT COUNT(*) AS n FROM event_judges WHERE event_id = ?", (event["id"],)),
          "| join code:", event["join_code"])
    assert event["status"] == "quote_requested", event["status"]

    step("Founder prices it, organizer accepts")
    login(FOUNDER, "Founder")
    post(f"/founders/quote/{event['id']}", per_team="50", min_fee="1000", note="Test price")
    login(ORGANIZER, "Priya Organizer")
    post(f"{base}/review", do="accept_quote")
    event = db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
    page(f"{base}", [event["join_code"], "Sent automatically."])
    print("   status:", event["status"], "| AI budget: Rs", event["ai_budget_paise"] // 100)
    assert event["status"] == "ready"

    phase = db.one("SELECT * FROM phases WHERE event_id = ?", (event["id"],))
    fields = db.all("SELECT * FROM form_fields WHERE phase_id = ? ORDER BY position", (phase["id"],))
    for t in TEAMS:
        step(f"Team {t['name']}: {len(t['people'])} students join with the code and submit")
        lead_name, lead_email = t["people"][0]
        login(lead_email, lead_name)
        post("/join", code=event["join_code"])
        post(f"/e/{event['slug']}/join", do="create", name=t["name"], github=t["github"])
        team = db.one("SELECT * FROM teams WHERE event_id = ? AND name = ?", (event["id"], t["name"]))
        for name, email in t["people"][1:]:
            login(email, name)
            post("/join", code=event["join_code"])
            post(f"/e/{event['slug']}/join", do="join", code=team["invite_code"], github="")
        login(lead_email, lead_name)
        post(f"/e/{event['slug']}/team", project_name=t["name"], tagline=t["tagline"], own_idea=t["idea"], repo_url=t["repo"],
             live_url=t["live"], github_username=t["github"], gallery_visible="1")
        answers = {}
        for f in fields:
            key = f"f_{f['id']}"
            if f["type"] == "chips":
                answers[key] = ["React", "JavaScript"] if "Bible" in t["name"] else ["Python", "Flask"]
            elif f["type"] == "video_url":
                continue
            else:
                answers[key] = t["idea"] + (" It is built for everyday readers." if f["type"] == "long_text" else "")
        r = c.post(f"/e/{event['slug']}/team/round/{phase['id']}", data={"csrf": csrf(), "do": "submit", **answers})
        sub = db.one("SELECT * FROM submissions WHERE team_id = ? AND phase_id = ?", (team["id"], phase["id"]))
        members = db.value("SELECT COUNT(*) AS n FROM team_members WHERE team_id = ?", (team["id"],))
        print(f"   team {team['slug']}: {members} people, submission {sub['status'] if sub else 'none'}")
        page(f"/e/{event['slug']}/team", ["Submit each round"])

    mails = db.all("SELECT to_email, subject FROM outbox WHERE kind = 'join_code' ORDER BY created_at")
    print()
    print(f"   join codes emailed at sign-in: {len(mails)} (to {', '.join(m['to_email'] for m in mails)})")
    assert {m["to_email"] for m in mails} == {e for t in TEAMS for _, e in t["people"]}, "every student, and only students"

    step("Founder ends the hackathon now (test button)")
    login(FOUNDER, "Founder")
    page("/founders/events", ["End it now (test)"])
    post(f"/founders/events/{event['id']}/end-now")
    event = db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
    print("   status:", event["status"], "| ends at:", event["ends_at"])

    step("The engine runs (GitHub facts, build + screenshots on the runner, reports, shortlist, deep review)")
    t0, last = time.time(), ""
    while time.time() - t0 < 1500:
        engine.tick(db)
        engine.run_due(db)
        rows = db.all("SELECT kind, status, COUNT(*) AS n FROM jobs WHERE event_id = ? GROUP BY kind, status ORDER BY kind", (event["id"],))
        now_state = ", ".join(f"{r['kind']}:{r['status']}x{r['n']}" for r in rows)
        if now_state != last:
            print(f"   [{int(time.time() - t0):4d}s] {now_state}", flush=True)
            last = now_state
        if not any(r["status"] in ("queued", "running") for r in rows) and rows:
            break
        time.sleep(10)
    return event


def show(event):
    event = db.one("SELECT * FROM events WHERE id = ?", (event["id"],))
    print("   event status:", event["status"], "| AI spent: Rs", round(event["ai_spent_paise"] / 100, 2))
    for f in db.all("SELECT j.kind, j.last_error, t.name FROM jobs j LEFT JOIN teams t ON t.id = j.team_id WHERE j.event_id = ? AND j.status = 'failed'", (event["id"],)):
        print("   FAILED:", f["kind"], f["name"], (f["last_error"] or "")[:300])

    step("What the judges see")
    login(JUDGES[0][1], JUDGES[0][0])
    home = page(f"/judge/{event['slug']}", ["How judging works"])
    for t in db.all("SELECT * FROM teams WHERE event_id = ?", (event["id"],)):
        rep = engine.latest_report(db, t["id"])
        facts = {k: engine.get_facts(db, t["id"], k) for k in ("repo", "commits", "build", "browser")}
        body = json.loads(rep["body"]) if rep else {}
        print(f"\n   --- {t['name']} ({rep['kind'] if rep else 'no report'}, model {rep['model'] if rep else '-'}, score {rep['score'] if rep else '-'})")
        print("   stack:", facts["repo"].get("stack"), "| files:", facts["repo"].get("file_count"), "| AI services:", facts["repo"].get("ai_services"))
        print("   commits:", {k: facts["commits"].get(k) for k in ("total", "before_start", "after_deadline", "contributors") if k in facts["commits"]})
        print("   build:", json.dumps(facts["build"])[:400])
        print("   browser:", json.dumps({k: v for k, v in facts["browser"].items() if k != "text"})[:400])
        print("   summary:", (body.get("summary") or "")[:500])
        page(f"/judge/{event['slug']}/t/{t['slug']}")
    print("\nRehearsal finished. Judge view checked for every team.")


if REPORT_ONLY:
    show(db.one("SELECT * FROM events ORDER BY created_at DESC"))
else:
    show(rehearse())
