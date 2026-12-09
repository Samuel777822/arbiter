"""Milestone 8: the organizer during and after the hackathon."""
import csv
import io

from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import FakeGitHub, FakeModels, all_, live_event, one, run_all
from tests.test_judges import judged_event


def test_teams_progress_announcements_and_starting_judging_early(app, monkeypatch):
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app)
    run_all("2026-12-05T10:00")
    page = c.get(f"/org/{org['slug']}/e/{slug}/teams").get_data(as_text=True)
    assert "FarmAssist" in page and f"/org/{org['slug']}/e/{slug}/judging" in page and "Arbiter" not in page.split("<thead>")[1].split("</thead>")[0]
    c.post(f"/org/{org['slug']}/e/{slug}/announce", data={"csrf": token, "title": "Pizza at 9", "body": "Ground floor", "email": "1"})
    lead = app.test_client()
    sign_in(lead, "lead0@college.edu")
    assert "Pizza at 9" in lead.get(f"/e/{slug}/team").get_data(as_text=True)
    assert len(all_("SELECT * FROM outbox WHERE kind = 'announcement'")) == 3

    assert c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token}).status_code == 400       # needs confirming
    c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token, "confirm": "yes"})
    assert one("SELECT status FROM events WHERE slug = ?", (slug,))["status"] == "judging"
    run_all("2026-12-05T11:00", rounds=60)                                         # judging runs on the code so far
    assert one("SELECT settings FROM events WHERE slug = ?", (slug,))["settings"].count("reports_ready") == 1


def test_results_combine_judges_and_arbiter_then_publish_with_awards(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    carbon = one("SELECT * FROM teams WHERE project_name = 'CampusCarbon'")
    crit = DB().all("SELECT * FROM criteria WHERE event_id = ?", (farm["event_id"],))
    judge.post(f"/judge/{slug}/t/{carbon['slug']}/score", data={"csrf": jtoken, **{f"s_{x['id']}": "9" for x in crit}})
    judge.post(f"/judge/{slug}/t/{farm['slug']}/score", data={"csrf": jtoken, **{f"s_{x['id']}": "6" for x in crit}})
    medi = one("SELECT * FROM teams WHERE project_name = 'MediQueue'")
    judge.post(f"/judge/{slug}/t/{medi['slug']}/score", data={"csrf": jtoken, **{f"s_{x['id']}": "7" for x in crit}})
    sealed = c.get(f"/org/{org['slug']}/e/{slug}/t/{farm['slug']}").get_data(as_text=True)
    assert "stay hidden until every judge has submitted" in sealed and "ritika@judges.org" not in sealed   # 9 Dec: sealed
    results = c.get(f"/org/{org['slug']}/e/{slug}/results").get_data(as_text=True)
    assert results.index("FarmAssist") < results.index("CampusCarbon")          # Arbiter's order until every judge submits
    c.post(f"/org/{org['slug']}/e/{slug}/judge-scores", data={"csrf": token, "email": "ada@judges.org", "do": "skip"})  # Ada never came
    judge.post(f"/judge/{slug}/submit", data={"csrf": jtoken})

    team_page = c.get(f"/org/{org['slug']}/e/{slug}/t/{farm['slug']}").get_data(as_text=True)
    assert "The judges' scores" in team_page and "ritika@judges.org" in team_page and "What Arbiter checked" in team_page
    results = c.get(f"/org/{org['slug']}/e/{slug}/results").get_data(as_text=True)
    assert results.index("CampusCarbon") < results.index("FarmAssist")          # the judges' scores now set the order (90 vs 60)
    winners = one("SELECT * FROM prizes WHERE event_id = ?", (farm["event_id"],))
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish", f"award_{carbon['id']}": winners["id"]})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    assert one("SELECT status FROM events WHERE slug = ?", (slug,))["status"] == "results"
    assert one("SELECT * FROM awards WHERE team_id = ?", (carbon["id"],))["label"] == "Winners"
    assert judge.post(f"/judge/{slug}/t/{farm['slug']}/score", data={"csrf": jtoken}).status_code == 403    # scores are final

    data = c.get(f"/org/{org['slug']}/e/{slug}/export.csv").data.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(data)))
    farm_row = next(r for r in rows if r["Project"] == "FarmAssist")
    assert farm_row["Arbiter score"] and farm_row["Judges' average"] == "60" and farm_row["Shortlist rank"]
    assert farm_row["Judges' final score"] == "60"                                     # one judge: normalising changes nothing


def test_organizers_only_see_their_own_event(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    farm = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    for url in (f"/org/{org['slug']}/e/{slug}/teams", f"/org/{org['slug']}/e/{slug}/t/{farm['slug']}",
                f"/org/{org['slug']}/e/{slug}/results", f"/org/{org['slug']}/e/{slug}/export.csv"):
        assert judge.get(url).status_code == 404, url                           # a judge is not an organizer
