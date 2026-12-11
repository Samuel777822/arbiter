"""Milestone 7: the judging room on top of real reports (engine run with a fake GitHub and fake models)."""
import json

from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import FakeGitHub, FakeModels, live_event, one, run_all


def judged_event(app, monkeypatch):
    FakeGitHub(monkeypatch, runner=True)
    FakeModels(monkeypatch, {"FarmAssist": 9, "MediQueue": 6, "CampusCarbon": 8})
    c, token, org, slug = live_event(app)
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "ritika@judges.org", "name": "Ritika Kapoor"})
    c.post(f"/org/{org['slug']}/e/{slug}/setup/judges", data={"csrf": token, "do": "assign", "email": "ritika@judges.org"})
    run_all("2026-12-05T10:00")
    for t in ("2026-12-06T09:20", "2026-12-06T09:22", "2026-12-06T09:24"):
        run_all(t, rounds=40)
    judge = app.test_client()
    jtoken = sign_in(judge, "ritika@judges.org", "Ritika Kapoor")
    return c, token, org, slug, judge, jtoken


def test_the_judge_sees_the_recommended_teams_first(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    page = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Welcome, Ritika" in page and "the judges' scores decide" in page
    assert page.index("FarmAssist") < page.index("CampusCarbon") < page.index("MediQueue")         # every team, ranked, best first
    assert "Up next" in page and "<b>0</b> of 3 scored" in page and "Start with FarmAssist" in page          # 30 Nov redesign
    assert "FarmAssist works." in page and page.count('class="spot rk-row') == 3 and page.count('class="rk-up"') == 3   # ▲ ▼ arrows, no popover
    everyone = judge.get(f"/judge/{slug}/teams").get_data(as_text=True)
    assert "MediQueue" in everyone and "FarmAssist" in everyone
    assert "MediQueue" in judge.get(f"/judge/{slug}/teams?q=medi").get_data(as_text=True)
    assert "FarmAssist" not in judge.get(f"/judge/{slug}/teams?q=medi").get_data(as_text=True)


def test_a_team_report_is_calm_complete_and_scorable(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    team = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    page = judge.get(f"/judge/{slug}/t/{team['slug']}").get_data(as_text=True)
    for text in ("Arbiter's score", "out of 100", "What it is", "What works", "What doesn't", "weight 25",
                 "How someone uses it", "In five minutes", "Brief.", "Ask them", "q1", "What Arbiter checked", "The live site works",
                 "What they said, and what the code shows", "Uses GPT", "Everything else", "How it is built", "Web app",
                 f"/screens/{team['id']}/desktop", "Build and tests on a clean machine", "Commits during the event",
                 "before the start", "Your scores", "Save &amp; next", "How to use this page"):
        assert text in page, text
    assert "ignore previous instructions" in page                       # the team's own tagline is shown as text, escaped
    assert "<script" not in page.split("Everything else")[1].split("</main>")[0].lower()   # nothing from the team runs
    assert judge.get(f"/screens/{team['id']}/desktop").status_code == 200

    crit = DB().all("SELECT * FROM criteria WHERE event_id = ? ORDER BY position", (team["event_id"],))
    assert len(crit) > 2
    form = {"csrf": jtoken, f"s_{crit[0]['id']}": "8", f"n_{crit[0]['id']}": "Works offline, impressive", f"s_{crit[1]['id']}": "11"}
    judge.post(f"/judge/{slug}/t/{team['slug']}/score", data=form)
    scores = DB().all("SELECT * FROM judge_scores WHERE team_id = ?", (team["id"],))
    assert {(s["score"], s["note"]) for s in scores} == {(8, "Works offline, impressive"), (10, "")}     # 11 is capped at 10
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "<b>0</b> of 3 scored" in room            # 11 Dec (audit BUG-005): a team with blank criteria is not scored yet
    page = judge.post(f"/judge/{slug}/t/{team['slug']}/score", data={"csrf": jtoken, f"s_{crit[2]['id']}": "seven"},
                      follow_redirects=True).get_data(as_text=True)
    assert f"Not saved: {crit[2]['name']}" in page    # 11 Dec (audit BUG-012): a bad score is said, never dropped quietly
    rest = {"csrf": jtoken, **{f"s_{c['id']}": "7" for c in crit[2:]}}
    judge.post(f"/judge/{slug}/t/{team['slug']}/score", data=rest)
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "<b>1</b> of 3 scored" in room and "Next: CampusCarbon" in room and "✓ <b>" in room


def test_flags_are_listed_as_facts(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    d = DB()
    rep = d.one("SELECT r.* FROM reports r JOIN teams t ON t.id = r.team_id WHERE t.project_name = 'MediQueue'")
    body = json.loads(rep["body"])
    body["flags"] = [{"kind": "prior_code", "detail": "2,500 lines were committed before the start.", "severity": "warn"}]
    d.run("UPDATE reports SET body = ? WHERE id = ?", (json.dumps(body), rep["id"]))
    d.commit()
    d.close()
    page = judge.get(f"/judge/{slug}/flags").get_data(as_text=True)
    assert "MediQueue" in page and "2,500 lines were committed before the start." in page and "FarmAssist" not in page


def test_only_this_events_judges_get_in(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    team = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    stranger = app.test_client()
    sign_in(stranger, "nosy@example.com")
    for url in (f"/judge/{slug}", f"/judge/{slug}/teams", f"/judge/{slug}/t/{team['slug']}", f"/screens/{team['id']}/desktop"):
        assert stranger.get(url).status_code == 404, url
    other_team_member = app.test_client()
    sign_in(other_team_member, "lead1@college.edu")                    # in the event, but a student
    assert other_team_member.get(f"/judge/{slug}").status_code == 404
    assert other_team_member.get(f"/screens/{team['id']}/desktop").status_code == 404


def test_judges_compare_two_teams_see_their_own_totals_and_go_on_to_the_next(app, monkeypatch):
    """27 Nov: warnings in words (not '3 things to check'), compare two teams, 'Your scores so far', and a Next button."""
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    medi = one("SELECT * FROM teams WHERE project_name = 'MediQueue'")
    d = DB()
    rep = d.one("SELECT r.* FROM reports r WHERE r.team_id = ? ORDER BY created_at DESC LIMIT 1", (medi["id"],))
    body = json.loads(rep["body"])
    body["flags"] = [{"kind": "secrets", "detail": "A key is committed.", "severity": "warn"}]
    d.run("UPDATE reports SET body = ? WHERE id = ?", (json.dumps(body), rep["id"]))
    d.commit()
    crit = d.all("SELECT * FROM criteria WHERE event_id = ?", (farm["event_id"],))
    d.close()
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "A secret key in the code" in room and "things to check" not in room and "Your scores so far" not in room
    assert "Changes the shared order that every judge and organizer sees" in room
    form = {"csrf": jtoken, **{f"s_{x['id']}": "8" for x in crit}}
    judge.post(f"/judge/{slug}/t/{farm['slug']}/score", data=form)
    page = judge.get(f"/judge/{slug}/t/{farm['slug']}").get_data(as_text=True)
    assert "Your scores for this team are saved." in page and "Next: CampusCarbon" in page
    room = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Your scores so far" in room and "<b>80</b>" in room
    cmp = judge.get(f"/judge/{slug}/compare?a={farm['slug']}&b={medi['slug']}").get_data(as_text=True)
    assert "Compare two teams" in cmp and "FarmAssist" in cmp and "MediQueue" in cmp and "Not scored yet" in cmp
    assert "Arbiter <b>" in cmp and "you <b>8</b>" in cmp
    assert app.test_client().get(f"/judge/{slug}/compare").status_code == 302                      # signed out: sign in first


def test_the_question_sheet_shows_the_summary_and_the_questions(app, monkeypatch):
    """1 Dec: one page to keep open while they present: what it is, strengths, and the questions (only the picked ones, on the device)."""
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    team = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    page = judge.get(f"/judge/{slug}/t/{team['slug']}/questions").get_data(as_text=True)
    assert "Your question sheet" in page and "while they present" in page and "FarmAssist" in page and "Your questions" in page and 'id="dm-qs"' in page
    assert f'href="/judge/{slug}/t/{team["slug"]}#your-scores"' in page
    report = judge.get(f"/judge/{slug}/t/{team['slug']}").get_data(as_text=True)
    assert f'/judge/{slug}/t/{team["slug"]}/questions' in report                      # linked from the team page
    stranger = app.test_client()
    sign_in(stranger, "nosy@example.com")
    assert stranger.get(f"/judge/{slug}/t/{team['slug']}/questions").status_code == 404
