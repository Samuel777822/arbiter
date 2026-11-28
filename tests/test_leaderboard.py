"""28 Nov: the leaderboard: a countdown before the deadline, no ranking at all until the organizer publishes the judges'
final decision, then the podium and the final order; the big screen for the ceremony."""
from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import one
from tests.test_judges import judged_event
from tests.test_teams import ready_event, student


def test_before_the_deadline_participants_see_a_countdown_and_strangers_see_nothing(app):
    c, token, org, slug, code = ready_event(app)
    lead, ltoken = student(app, "ananya@college.edu", "Ananya")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    page = lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)
    assert "Submissions close in" in page and "final decision is published" in page and "<b>1</b><span>teams</span>" in page
    assert app.test_client().get(f"/e/{slug}/leaderboard").status_code == 302          # signed out: sign in first
    stranger, _ = student(app, "nobody@else.edu")
    assert stranger.get(f"/e/{slug}/leaderboard").status_code == 404
    assert c.get(f"/e/{slug}/leaderboard?screen=1").status_code == 200                # the organizer opens the big screen


def test_no_ranking_until_the_results_are_published_then_the_podium(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    lead = app.test_client()
    sign_in(lead, "lead0@college.edu")
    page = lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)              # judging: Arbiter has ranked every team...
    assert "the judges are deciding" in page and "FarmAssist" not in page and "MediQueue" not in page   # ...but nobody sees it
    c.post(f"/org/{org['slug']}/e/{slug}/leaderboard", data={"csrf": token, "after": "winners", "public": "1"})
    assert "FarmAssist" not in lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    prize = one("SELECT * FROM prizes WHERE event_id = ?", (farm["event_id"],))
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish", f"award_{farm['id']}": prize["id"]})
    visitor = app.test_client().get(f"/e/{slug}/leaderboard").get_data(as_text=True)      # public after the results
    assert 'class="podium"' in visitor and "Award winners" in visitor and "FarmAssist" in visitor
    assert visitor.count('class="lb-rank"') == 1                                          # winners only: the others stay private
    c.post(f"/org/{org['slug']}/e/{slug}/leaderboard", data={"csrf": token, "after": "full"})
    assert app.test_client().get(f"/e/{slug}/leaderboard").status_code == 302             # not public any more
    page = lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)
    assert "Every team" in page and page.count('class="lb-rank"') == 3 and "your team" in page
