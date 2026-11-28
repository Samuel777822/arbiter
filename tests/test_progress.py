"""The live judging progress board: every team's steps, counts, a time estimate, the spend (never for judges), and 204 when
nothing changed."""
from arbiter import progress
from arbiter.db import DB, new_id, now
from tests.conftest import sign_in
from tests.test_engine import FakeGitHub, FakeModels, live_event, one, run_all


def add_judge(app, c, token, org, slug):
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "ritika@judges.org", "name": "Ritika"})
    c.post(f"/org/{org['slug']}/e/{slug}/setup/judges", data={"csrf": token, "do": "assign", "email": "ritika@judges.org"})
    judge = app.test_client()
    sign_in(judge, "ritika@judges.org", "Ritika")
    return judge


def test_founders_organizers_and_judges_watch_but_only_founders_see_money(app, monkeypatch):
    FakeGitHub(monkeypatch, runner=True)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app)
    judge = add_judge(app, c, token, org, slug)
    run_all("2026-12-05T10:00")
    run_all("2026-12-06T09:20", rounds=40)
    page = c.get(f"/progress/{slug}").get_data(as_text=True)
    assert "Judging progress" in page and "Organizer view" in page and 'data-live="/progress/' in page
    assert "AI spent" not in page and "₹" not in page.split("<main>")[1].split("</main>")[0]       # 27 Nov: money is founders' only
    assert "participants joined" in page and "projects with code" in page and "Ready for the judges" in page
    assert f'href="/org/{org["slug"]}/e/{slug}/teams"' in page                                 # a way back
    jpage = judge.get(f"/progress/{slug}").get_data(as_text=True)
    assert "Judging progress" in jpage and "Judge view" in jpage and "AI spent" not in jpage and "₹" not in jpage
    founder = app.test_client()
    sign_in(founder, "founder@arbiter.test")
    fpage = founder.get(f"/progress/{slug}").get_data(as_text=True)
    assert "Founder console" in fpage and "AI spent" in fpage and "AI calls" in fpage and "Full run report" in fpage
    assert "<details class=\"pb-item" in fpage and "Tokens in / out" in fpage                     # every team's steps and calls
    stranger = app.test_client()
    sign_in(stranger, "nobody@else.org")
    assert stranger.get(f"/progress/{slug}").status_code == 404
    assert stranger.get(f"/progress/{slug}/live").status_code == 404


def test_the_live_answer_is_204_when_nothing_changed(app, monkeypatch):
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app, n_teams=2)
    first = c.get(f"/progress/{slug}/live")
    assert first.status_code == 200 and first.headers["X-Live-Hash"] and "pb-row" in first.get_data(as_text=True)
    same = c.get(f"/progress/{slug}/live", headers={"X-Live-Hash": first.headers["X-Live-Hash"]})
    assert same.status_code == 204 and same.data == b""
    c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token, "confirm": "yes"})       # something changed
    changed = c.get(f"/progress/{slug}/live", headers={"X-Live-Hash": first.headers["X-Live-Hash"]})
    assert changed.status_code == 200 and changed.headers["X-Live-Hash"] != first.headers["X-Live-Hash"]


def test_each_team_shows_its_steps_while_judging_runs_then_all_done(app, monkeypatch):
    FakeGitHub(monkeypatch, runner=True)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app)
    run_all("2026-12-05T10:00")
    c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token, "confirm": "yes"})
    d = DB()
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    b = progress.board(d, e)
    d.close()
    assert b["judging"] and not b["finished"] and b["teams"] == 3 and b["eta"]["minutes"] >= 1
    assert all(r["status"] == "waiting" and r["current"] == "code" for r in b["rows"])
    assert [s[0] for s in b["rows"][0]["steps"]] == ["code", "build", "site", "report", "rank", "deep", "done"]
    run_all("2026-12-05T11:00", rounds=3)                                    # part of the way: some steps done, some not
    d = DB()
    mid = progress.board(d, e)
    d.close()
    assert 0 < mid["percent"] < 100
    run_all("2026-12-05T11:05", rounds=60)
    d = DB()
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    end = progress.board(d, e)
    d.close()
    assert end["finished"] and end["percent"] == 100 and end["counts"]["done"] == 3 and end["eta"] is None
    page = c.get(f"/progress/{slug}").get_data(as_text=True)
    assert "The judging room is open" in page and page.count('class="pb-item done"') == 3


def test_a_failed_step_is_red_with_a_plain_reason(app, monkeypatch):
    FakeGitHub(monkeypatch, broken={"mediqueue"})
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app)
    run_all("2026-12-05T10:00")
    c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token, "confirm": "yes"})
    d = DB()
    d.run("UPDATE jobs SET attempts = 2 WHERE kind = 'facts'")                  # the last try
    d.commit()
    d.close()
    run_all("2026-12-05T11:00", rounds=6)
    d = DB()
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    b = progress.board(d, e)
    d.close()
    row = next(r for r in b["rows"] if r["team"]["project_name"] == "MediQueue")
    code = next(s for s in row["steps"] if s[0] == "code")
    assert code[2] == "failed" and "could not be opened" in code[3]
    assert b["rows"][0]["team"]["project_name"] == "MediQueue"                 # what needs a look comes first


def test_the_estimate_for_200_teams_with_10_jobs_at_once_is_under_an_hour(app, monkeypatch):
    c, token, org, slug = live_event(app, n_teams=1)
    d = DB()
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    d.run("UPDATE events SET status = 'judging', max_deep_reviews = 25 WHERE id = ?", (e["id"],))
    for i in range(199):
        d.insert("teams", {"id": new_id(), "event_id": e["id"], "name": f"T{i}", "slug": f"t{i}", "repo_url": "https://github.com/a/b",
                           "invite_code": f"C{i:07d}", "created_by": "x", "created_at": now()})
    d.commit()
    e = d.one("SELECT * FROM events WHERE id = ?", (e["id"],))
    monkeypatch.setenv("ARBITER_WORKERS", "10")
    b = progress.board(d, e)
    d.close()
    assert b["teams"] == 200
    assert 20 <= b["eta"]["minutes"] <= 60 and b["eta"]["at_most"] >= b["eta"]["minutes"]
    assert b["eta"]["text"].startswith("about") and b["eta"]["most_text"].startswith("at most")
    assert progress.say_minutes(75) == "1 hour 15 minutes" and progress.say_minutes(1) == "a minute"


def test_measured_step_times_replace_the_defaults(app):
    d = DB()
    for i in range(5):
        d.insert("jobs", {"id": new_id(), "kind": "review", "event_id": "e", "team_id": "t", "payload": "{}", "dedupe": "", "status": "done",
                          "attempts": 1, "run_at": now(), "lease_until": "", "last_error": "", "created_at": now(),
                          "started_at": "2026-12-06T10:00:00+00:00", "finished_at": "2026-12-06T10:00:30+00:00"})
    d.commit()
    assert progress.measured_seconds(d)["review"] == 30 and progress.measured_seconds(d)["deep"] == progress.DEFAULT_SECONDS["deep"]
    d.close()
    assert progress.plain_error("GitHubError: Repository or commit not found") == "The repository could not be opened (it may be private or deleted)."


def test_students_get_a_calm_message_never_the_board(app, monkeypatch):
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app, n_teams=1)
    run_all("2026-12-06T09:20", rounds=1)                                   # judging has started
    from arbiter.db import DB
    d = DB()
    d.run("UPDATE events SET status = 'judging' WHERE slug = ?", (slug,))
    d.commit()
    d.close()
    student = app.test_client()
    sign_in(student, "lead0@college.edu")
    page = student.get(f"/progress/{slug}").get_data(as_text=True)
    assert "Judging is under way" in page and "wait for the judges" in page and "pb-rows" not in page and "₹" not in page
    assert student.get(f"/progress/{slug}/live").status_code == 404


def test_the_countdown_counts_a_retry_wait(app, monkeypatch):
    from datetime import timedelta
    from arbiter import clock, progress
    from arbiter.db import DB
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app, n_teams=2)
    run_all("2026-12-06T09:20", rounds=1)
    d = DB()
    event = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    d.run("UPDATE events SET status = 'judging' WHERE id = ?", (event["id"],))
    event["status"] = "judging"
    calm = progress.estimate(d, event, progress.board(d, event)["rows"])
    later = (clock.utcnow() + timedelta(minutes=9)).isoformat(timespec="seconds")
    d.run("UPDATE jobs SET status = 'queued', attempts = 1, run_at = ? WHERE event_id = ? AND kind = 'facts'", (later, event["id"]))
    waiting = progress.estimate(d, event, progress.board(d, event)["rows"])
    d.close()
    assert waiting["retrying"] and waiting["seconds"] >= 9 * 60 and waiting["seconds"] > calm["seconds"]
