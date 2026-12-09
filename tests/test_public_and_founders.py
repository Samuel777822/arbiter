"""Milestones 9-10: the public gallery and permanent project pages; the founders' console (hackathons, engine health, delete)."""
from arbiter import teams as tm
from arbiter.db import DB
from tests.conftest import sign_in, without_judges
from tests.test_engine import all_, one
from tests.test_judges import judged_event


def published(app, monkeypatch):
    c, token, org, slug, judge, jtoken = judged_event(app, monkeypatch)
    carbon = one("SELECT * FROM teams WHERE project_name = 'CampusCarbon'")
    winners = one("SELECT * FROM prizes WHERE event_id = ?", (carbon["event_id"],))
    return c, token, org, slug, carbon, winners


def test_the_gallery_opens_only_with_the_results_and_shows_only_what_teams_chose(app, monkeypatch):
    c, token, org, slug, carbon, winners = published(app, monkeypatch)
    visitor = app.test_client()
    assert visitor.get(f"/g/{slug}").status_code == 404                                  # judging still going
    d = DB()
    d.run("UPDATE teams SET gallery_visible = 1 WHERE project_name != 'MediQueue'")      # teams opt in (27 Nov: off by default)
    d.commit()
    d.close()
    without_judges(c, token, f"/org/{org['slug']}/e/{slug}")
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish", f"award_{carbon['id']}": winners["id"]})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    page = visitor.get(f"/g/{slug}").get_data(as_text=True)
    assert "CampusCarbon" in page and "FarmAssist" in page and "MediQueue" not in page
    assert page.index("CampusCarbon") < page.index("FarmAssist") and "Winners" in page            # award winners first
    assert visitor.get(f"/g/{slug}/shot/{carbon['id']}.png").status_code == 200
    hidden = one("SELECT * FROM teams WHERE project_name = 'MediQueue'")
    assert visitor.get(f"/g/{slug}/shot/{hidden['id']}.png").status_code == 404
    assert visitor.get(f"/p/{slug}/{hidden['slug']}").status_code == 404


def test_a_project_page_is_shareable_and_private_things_stay_private(app, monkeypatch):
    c, token, org, slug, carbon, winners = published(app, monkeypatch)
    d = DB()
    d.run("UPDATE teams SET gallery_visible = 1 WHERE id = ?", (carbon["id"],))           # the team chose to show it
    d.commit()
    d.close()
    without_judges(c, token, f"/org/{org['slug']}/e/{slug}")
    c.post(f"/org/{org['slug']}/e/{slug}/results", data={"csrf": token, "do": "publish", f"award_{carbon['id']}": winners["id"]})
    c.post(f"/org/{org['slug']}/e/{slug}/publish", data={"csrf": token})                 # the final check: publish anyway
    page = app.test_client().get(f"/p/{slug}/{carbon['slug']}").get_data(as_text=True).split("<main>")[1].split("</main>")[0]   # the page itself, not the site footer
    assert "CampusCarbon" in page and "Built at" in page and "Winners" in page and "Open the app" in page
    for private in ("@college.edu", "Arbiter's score", "judge", "Ask them", "flags", "Not passed"):
        assert private not in page, private


def test_founders_see_spending_and_engine_health_and_can_retry(app, monkeypatch):
    c, token, org, slug, carbon, winners = published(app, monkeypatch)
    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    events = founder.get("/founders/events").get_data(as_text=True)
    assert "Where the AI money goes" in events and "DeepSeek" in events and "Claude Sonnet" in events and "Writing a team" in events
    d = DB()
    job = d.one("SELECT * FROM jobs WHERE kind = 'review'")
    d.run("UPDATE jobs SET status = 'failed', last_error = 'GitHubError: rate limit' WHERE id = ?", (job["id"],))
    d.commit()
    d.close()
    health = founder.get("/founders/health").get_data(as_text=True)
    assert "GitHubError: rate limit" in health and "Could not be done" in health and "GitHub asked us to slow down" in health
    founder.post(f"/founders/jobs/{job['id']}/retry", data={"csrf": ftoken})
    assert one("SELECT status FROM jobs WHERE id = ?", (job["id"],))["status"] == "queued"
    for url in ("/founders/events", "/founders/health"):
        assert c.get(url).status_code == 404                                              # organizers can't see this


def test_delete_on_request_needs_the_exact_name_and_removes_everything(app, monkeypatch):
    c, token, org, slug, carbon, winners = published(app, monkeypatch)
    event = one("SELECT * FROM events WHERE slug = ?", (slug,))
    shots = all_("SELECT key FROM stored_files WHERE key LIKE ?", (event["id"] + "/%",))
    assert shots                                                                         # its screenshots, in the database
    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    founder.post("/founders/delete", data={"csrf": ftoken, "kind": "event", "id": event["id"], "confirm": "wrong name"})
    assert one("SELECT id FROM events WHERE id = ?", (event["id"],))
    founder.post("/founders/delete", data={"csrf": ftoken, "kind": "event", "id": event["id"], "confirm": event["name"]})
    assert one("SELECT id FROM events WHERE id = ?", (event["id"],)) is None
    for table in ("teams", "jobs", "agent_runs", "criteria", "phases", "event_judges"):
        assert not all_(f"SELECT 1 AS x FROM {table} WHERE event_id = ?", (event["id"],)), table
    assert not all_("SELECT 1 AS x FROM reports") and not all_("SELECT 1 AS x FROM commits") and not all_("SELECT 1 AS x FROM stored_files")
    assert one("SELECT * FROM audit_log WHERE action = 'event_deleted_on_request'")["detail"].count(event["name"]) == 1
    founder.post("/founders/delete", data={"csrf": ftoken, "kind": "org", "id": org["id"], "confirm": org["name"]})
    assert one("SELECT id FROM organizations WHERE id = ?", (org["id"],)) is None
    assert not all_("SELECT 1 AS x FROM org_judges WHERE org_id = ?", (org["id"],))
