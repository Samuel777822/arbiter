"""28 Nov: the leaderboard: a countdown before the deadline, no ranking at all until the organizer publishes the judges'
final decision, then the podium and the final order; the big screen for the ceremony."""
from arbiter.db import DB
from tests.conftest import sign_in, without_judges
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
    assert "The judges are deciding" in page and "Teams in the running" in page and "FarmAssist" in page   # every team, A to Z...
    assert 'class="lb-rank"' not in page and 'class="podium"' not in page and "Being judged" in page          # ...never ranked
    c.post(f"/org/{org['slug']}/e/{slug}/leaderboard", data={"csrf": token, "after": "winners", "public": "1"})
    assert 'class="podium"' not in lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    prize = one("SELECT * FROM prizes WHERE event_id = ?", (farm["event_id"],))
    without_judges(c, token, f"/org/{org['slug']}/e/{slug}")
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish", f"award_{farm['id']}": prize["id"]})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    visitor = app.test_client().get(f"/e/{slug}/leaderboard").get_data(as_text=True)      # public after the results
    assert 'class="podium"' in visitor and "Prize winners" in visitor and "First place" in visitor and "FarmAssist" in visitor
    assert visitor.count('class="lb-rank"') == 1                                          # winners only: the others stay private
    c.post(f"/org/{org['slug']}/e/{slug}/leaderboard", data={"csrf": token, "after": "full"})
    assert app.test_client().get(f"/e/{slug}/leaderboard").status_code == 302             # not public any more
    page = lead.get(f"/e/{slug}/leaderboard").get_data(as_text=True)
    assert "Final standings" in page and page.count('class="lb-rank"') == 3 and "your team" in page


def test_normalised_scores_even_out_a_strict_and_a_generous_judge():
    from arbiter.ranking import normalise
    # The strict judge gives 40/50/60; the generous one 80/90/100 to the same three teams, but in the opposite order.
    fair = normalise({"strict": {"a": 60, "b": 50, "c": 40}, "kind": {"a": 80, "b": 90, "c": 100}})
    assert fair["a"] == fair["b"] == fair["c"] == 70                                  # each judge's preferences cancel out
    fair = normalise({"strict": {"a": 60, "b": 50, "c": 40}, "kind": {"a": 100, "b": 90, "c": 80}})
    assert fair["a"] > fair["b"] > fair["c"]                                          # they agree: the order holds
    # A generous judge's wide range no longer drowns a strict judge out: the plain average says a; normalised, it's a tie
    wide = normalise({"wide": {"a": 95, "b": 55, "c": 75}, "narrow": {"a": 60, "b": 70, "c": 65}})
    assert round(wide["a"], 6) == round(wide["b"], 6) == round(wide["c"], 6)
    assert normalise({"only": {"a": 80, "b": 70, "c": 55}}) == {"a": 80, "b": 70, "c": 55}   # one judge: exactly their scores
    assert normalise({"only": {"a": 55}}) == {"a": 55}                                # too few teams: kept as given
    same = normalise({"flat": {"a": 70, "b": 70, "c": 70}, "real": {"a": 90, "b": 60, "c": 75}})
    assert same["a"] > same["c"] > same["b"]                                          # a judge with no preference moves nothing


def test_publishing_emails_every_participant_once(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    without_judges(c, token, f"/org/{org['slug']}/e/{slug}")
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish"})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    mails = DB().all("SELECT * FROM outbox WHERE kind = 'results'")
    assert mails and all("have been announced" in m["body"] and "/team/results" in m["body"] for m in mails)
    assert len({m["to_email"] for m in mails}) == len(mails)
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish"})      # again: no second email
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    assert len(DB().all("SELECT * FROM outbox WHERE kind = 'results'")) == len(mails)
