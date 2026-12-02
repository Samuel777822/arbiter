"""27 Nov: organizers register on their own clean page: the organization, themselves, and each judge in detail (one judge
box by default, more on request). Setup steps say clearly where to press next."""
from arbiter.db import DB
from tests.conftest import sign_in

GOOD = {"name": "RV Coding Club", "kind": "college", "city": "Bengaluru", "website": "https://rvce.edu.in", "about": "Twice a year.",
        "contact_name": "Meera Iyer", "contact_role": "Faculty coordinator", "phone": "+91 98765 43210",
        "judge_name": ["Asha Rao", "Vikram N"], "judge_email": ["ASHA@judges.org", "vikram@judges.org"],
        "judge_title": ["Senior Engineer", "Professor of CS"], "judge_affiliation": ["Google", "RVCE"],
        "judge_expertise": ["AI/ML", "Web"], "judge_linkedin": ["https://linkedin.com/in/asha", "not a link"]}


def test_the_organize_page_needs_sign_in_and_starts_with_one_judge(client):
    assert client.get("/organize").status_code == 302
    sign_in(client, "meera@rvce.edu.in", "Meera Iyer")
    page = client.get("/organize").get_data(as_text=True)
    assert page.count("data-judge>") == 1 and "Add another judge" in page
    assert "Qualification or title" in page and 'value="Meera Iyer"' in page
    assert client.get("/organize?judges=3").get_data(as_text=True).count("data-judge>") == 3
    welcome = client.get("/welcome").get_data(as_text=True)
    assert 'href="/organize"' in welcome and 'name="judges"' not in welcome           # no crowded form on the welcome page


def test_registering_saves_the_organizer_and_every_judge_in_detail(client):
    token = sign_in(client, "meera@rvce.edu.in", "Meera")
    resp = client.post("/organizations", data={"csrf": token, **GOOD})
    assert resp.status_code == 302
    d = DB()
    org = d.one("SELECT * FROM organizations")
    assert org["name"] == "RV Coding Club" and org["contact_name"] == "Meera Iyer" and org["contact_role"] == "Faculty coordinator"
    judges = d.all("SELECT * FROM org_judges ORDER BY email")
    d.close()
    assert [(j["email"], j["name"], j["title"], j["affiliation"]) for j in judges] == [
        ("asha@judges.org", "Asha Rao", "Senior Engineer", "Google"), ("vikram@judges.org", "Vikram N", "Professor of CS", "RVCE")]
    assert judges[0]["linkedin"] == "https://linkedin.com/in/asha" and judges[1]["linkedin"] == ""   # only real links


def test_mistakes_are_explained_and_nothing_typed_is_lost(client):
    token = sign_in(client, "meera@rvce.edu.in")
    bad = {**GOOD, "city": "", "phone": "12", "judge_email": ["asha@judges.org", "asha@judges.org"], "judge_title": ["", "Prof"]}
    resp = client.post("/organizations", data={"csrf": token, **bad})
    assert resp.status_code == 400
    page = resp.get_data(as_text=True)
    for text in ("Please give your city", "WhatsApp number", "Judge 2: asha@judges.org is listed twice", "Judge 1: please give their qualification"):
        assert text in page, text
    assert 'value="RV Coding Club"' in page and 'value="Vikram N"' in page and page.count("data-judge>") == 2
    d = DB()
    assert d.value("SELECT COUNT(*) AS n FROM organizations") == 0
    d.close()


def test_signed_out_visitors_only_see_what_arbiter_is_and_actions_start_with_sign_in(client):
    for url in ("/", "/pricing", "/how-it-works", "/demo"):
        page = client.get(url).get_data(as_text=True)
        assert 'href="/organize"' not in page and "Get your price" not in page and "Ask for a price" not in page, url
    assert 'href="/login?next=/organize">Sign in to get started' in client.get("/").get_data(as_text=True)
    assert "Organizers pay nothing" in client.get("/pricing").get_data(as_text=True)
    sign_in(client, "meera@rvce.edu.in")
    assert 'href="/organize">Host a hackathon' in client.get("/").get_data(as_text=True)      # signed in: the action


def test_setup_marks_where_to_start_and_every_row_has_an_arrow(app):
    from tests.test_setup import approved_org, new_event
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    page = c.get(base).get_data(as_text=True)
    assert 'class="list go"' in page and "Start here →" in page and "Tap a section to open it" in page
    assert page.count('class="row next"') == 1
    home = c.get(f"/org/{org['slug']}").get_data(as_text=True)
    assert "press its button" in home


def test_organizers_can_add_teams_from_their_repositories(app):
    from tests.test_engine import live_event
    c, token, org, slug = live_event(app, n_teams=0)
    url = f"/org/{org['slug']}/e/{slug}/teams/add"
    lines = ("Team Daemon, https://github.com/Samuel777822/incident-agent, https://incident-agent-portal.onrender.com/\n"
             "https://github.com/octocat/Spoon-Knife\n"
             "No Repo Team, https://example.com\n"
             "Team Daemon again, https://github.com/Samuel777822/incident-agent\n")
    c.post(url, data={"csrf": token, "lines": lines})
    d = DB()
    teams = d.all("SELECT t.name, t.repo_url, t.live_url FROM teams t JOIN events e ON e.id = t.event_id WHERE e.slug = ? ORDER BY t.name", (slug,))
    subs = d.all("SELECT s.status FROM submissions s JOIN teams t ON t.id = s.team_id JOIN events e ON e.id = t.event_id WHERE e.slug = ?", (slug,))
    d.close()
    assert [(t["name"], t["repo_url"], t["live_url"]) for t in teams] == [
        ("Spoon-Knife", "https://github.com/octocat/Spoon-Knife", ""),
        ("Team Daemon", "https://github.com/Samuel777822/incident-agent", "https://incident-agent-portal.onrender.com/")]
    assert subs and all(s["status"] == "submitted" for s in subs)
    page = c.get(f"/org/{org['slug']}/e/{slug}/teams").get_data(as_text=True)
    assert "Line 3: no GitHub repository link" in page and "already here" in page and "Add teams yourself" in page


def test_founders_see_a_run_report_with_every_ai_call(app, monkeypatch):
    from tests.test_engine import FakeGitHub, FakeModels, live_event, run_all
    from tests.conftest import sign_in as sign
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app, n_teams=3)
    run_all("2026-12-05T10:00")
    run_all("2026-12-06T09:20", rounds=40)
    d = DB()
    event = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    calls = d.value("SELECT COUNT(*) AS n FROM agent_runs WHERE event_id = ?", (event["id"],))
    d.close()
    founder = app.test_client()
    sign(founder, "founder@arbiter.test")
    page = founder.get(f"/founders/events/{event['id']}/report").get_data(as_text=True)
    assert "Where the money went" in page and "Every AI call" in page and "Each team" in page and "How long each step took" in page
    assert "Report on a team" in page and "deep review" in page.lower()
    csv = founder.get(f"/founders/events/{event['id']}/report.csv").get_data(as_text=True)
    assert csv.count("\n") == calls + 1 and csv.startswith("started_at,")
    assert "Run report" in founder.get("/founders/events").get_data(as_text=True)
    assert c.get(f"/founders/events/{event['id']}/report").status_code in (302, 403, 404)   # organizers cannot


def test_founders_can_open_every_organization_to_support_it(app):
    from tests.test_setup import approved_org, new_event
    from tests.conftest import sign_in as sign
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    founder = app.test_client()
    sign(founder, "founder@arbiter.test")
    assert founder.get(f"/org/{org['slug']}").status_code == 200
    assert founder.get(base).status_code == 200
    assert f'href="/org/{org["slug"]}">Open its pages' in founder.get("/founders").get_data(as_text=True)
    stranger = app.test_client()
    sign(stranger, "someone@else.org")
    assert stranger.get(f"/org/{org['slug']}").status_code == 404                 # still private to everyone else


def test_a_nothing_here_page_never_claims_a_role(client):
    sign_in(client, "student@college.edu")
    page = client.get("/founders").get_data(as_text=True)
    assert "Nothing here" in page and "Founder console" not in page


def test_an_empty_repository_fails_at_once_and_says_so_plainly():
    from arbiter import engine, github, progress
    assert engine.never_retry(github.GitHubError("The repository is empty (nothing has been pushed to it)", 409))
    assert engine.never_retry(github.GitHubError("Repository or commit not found", 404))
    assert not engine.never_retry(github.GitHubError("GitHub refused (rate limit or no access)", 403))   # that one passes
    assert not engine.never_retry(RuntimeError("anything"))
    assert progress.plain_error("GitHubError: The repository is empty (nothing has been pushed to it)") == \
        "The repository is empty: nothing has been pushed to it."


def test_a_streamed_answer_is_put_back_together_with_its_cost():
    from arbiter import ai
    lines = [": OPENROUTER PROCESSING", "", 'data: {"choices":[{"delta":{"content":"{\\"a\\": "}}]}',
             'data: {"choices":[{"delta":{"content":"1}"},"finish_reason":"stop"}]}',
             'data: {"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":7,"cost":0.0123,"prompt_tokens_details":{"cached_tokens":100}}}',
             "data: [DONE]"]
    out = ai.read_stream("m", lines)
    assert out == {"text": '{"a": 1}', "finish": "stop", "tokens_in": 120, "tokens_out": 7, "cached": 100, "cost_usd": 0.0123}
    import pytest
    with pytest.raises(ai.AIUnavailable):
        ai.read_stream("m", ['data: {"error":{"message":"overloaded"}}'])


def test_a_lost_connection_is_recorded_as_a_failed_call(app, monkeypatch):
    from arbiter import ai
    from tests.test_engine import live_event
    c, token, org, slug = live_event(app, n_teams=0)

    def dropped(model, messages, max_tokens, json_mode):
        raise TimeoutError("connection went quiet")
    monkeypatch.setattr(ai, "TRANSPORT", dropped)
    d = DB()
    event = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    import pytest
    with pytest.raises(ai.AIUnavailable):
        ai.call(d, event=event, team_id="", step="deep", role="deep", system="s", user="u")
    rows = d.all("SELECT status, error FROM agent_runs WHERE event_id = ?", (event["id"],))
    d.close()
    assert rows and all(r["status"] == "failed" and "quiet" in r["error"] for r in rows)        # never left "running"


def test_other_organizers_given_at_sign_up_become_organizers(client):
    token = sign_in(client, "meera@rvce.edu.in", "Meera")
    client.post("/organizations", data={"csrf": token, **GOOD, "co_email": ["ravi@rvce.edu.in", "", "MEERA@rvce.edu.in"]})
    d = DB()
    invites = [r["email"] for r in d.all("SELECT email FROM org_invites")]
    d.close()
    assert invites == ["ravi@rvce.edu.in"]                                    # blank and the sign-up's own email skipped


def test_organizers_see_the_judging_room_but_only_judges_score(app, monkeypatch):
    from tests.test_engine import FakeGitHub, FakeModels, live_event, run_all
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app, n_teams=2)
    run_all("2026-12-05T10:00")
    run_all("2026-12-06T09:20", rounds=40)
    room = c.get(f"/judge/{slug}")
    assert room.status_code == 200 and "teams ranked" in room.get_data(as_text=True)
    d = DB()
    team = d.one("SELECT t.* FROM teams t JOIN events e ON e.id = t.event_id WHERE e.slug = ? LIMIT 1", (slug,))
    d.close()
    page = c.get(f"/judge/{slug}/t/{team['slug']}").get_data(as_text=True)
    assert "exactly what your judges" in page and 'action="/judge/' + slug not in page.split("Judges' scores")[1][:400]
    assert c.post(f"/judge/{slug}/t/{team['slug']}/score", data={"csrf": token}).status_code == 404     # organizers can't score
