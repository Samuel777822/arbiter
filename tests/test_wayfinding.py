"""23 Nov: every page has a sketch, a way back and says whose view it is; organizations register with their judges; the
join code is easy to find and share; a laptop-only button ends a hackathon now for testing; private repositories reach
the runner through GitHub's short-lived download link."""
from arbiter import github, people
from arbiter.db import DB
from arbiter.wayfinding import ARTS, PLACES, place
from tests.conftest import sign_in
from tests.test_engine import FakeGitHub, FakeModels, live_event, one, run_all


def approved_org(app, judges="Asha Rao, asha@judges.org, AI/ML\nvikram@judges.org"):
    c = app.test_client()
    token = sign_in(c, "owner@college.edu", "Priya")
    c.post("/organizations", data={"csrf": token, "name": "Test Club", "kind": "college", "judges": judges})
    d = DB()
    org = d.one("SELECT * FROM organizations WHERE name = 'Test Club'")
    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    founder.post(f"/founders/org/{org['id']}/status", data={"csrf": ftoken, "status": "approved"})
    return c, token, d.one("SELECT * FROM organizations WHERE id = ?", (org["id"],))


def test_parse_judges_takes_name_email_expertise_in_any_order():
    got = people.parse_judges("Asha Rao, ASHA@x.org, AI/ML, web\nvik@x.org\n\nnot an email line\nasha@x.org, again\nMeera; m@x.org")
    assert got == [{"email": "asha@x.org", "name": "Asha Rao", "expertise": "AI/ML, web"},
                   {"email": "vik@x.org", "name": "", "expertise": ""},
                   {"email": "m@x.org", "name": "Meera", "expertise": ""}]


def test_an_organization_registers_with_its_judges_and_new_hackathons_get_them(app):
    c = app.test_client()
    token = sign_in(c, "owner@college.edu", "Priya")
    resp = c.post("/organizations", data={"csrf": token, "name": "No Judges Club", "kind": "college", "judges": "nobody"})
    assert resp.status_code == 302 and "/welcome" in resp.headers["Location"]
    assert DB().one("SELECT * FROM organizations WHERE name = 'No Judges Club'") is None          # judges are required

    c, token, org = approved_org(app)
    judges = DB().all("SELECT email, name, expertise FROM org_judges WHERE org_id = ? ORDER BY email", (org["id"],))
    assert [(j["email"], j["name"]) for j in judges] == [("asha@judges.org", "Asha Rao"), ("vikram@judges.org", "")]
    c.post(f"/org/{org['slug']}/events", data={"csrf": token, "name": "Spring Hack"})
    event = DB().one("SELECT * FROM events WHERE org_id = ?", (org["id"],))
    on_it = {r["email"] for r in DB().all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],))}
    assert on_it == {"asha@judges.org", "vikram@judges.org"}
    assert DB().value("SELECT COUNT(*) AS n FROM outbox WHERE kind = 'judge_assigned'", (), 0) == 2


def test_the_organizer_sees_the_steps_and_a_big_join_code(app):
    c, token, org = approved_org(app)
    home = c.get(f"/org/{org['slug']}").get_data(as_text=True)
    assert "The next step is marked" in home and 'class="next"' in home and "Create a hackathon" in home
    c.post(f"/org/{org['slug']}/events", data={"csrf": token, "name": "Spring Hack"})
    event = DB().one("SELECT * FROM events WHERE org_id = ?", (org["id"],))
    setup = c.get(f"/org/{org['slug']}/e/{event['slug']}/setup").get_data(as_text=True)
    assert f'<span class="code" id="joincode">{event["join_code"]}</span>' in setup
    assert "Send on WhatsApp" in setup and f"/e/{event['slug']}" in setup
    assert "from the moment the hackathon is ready" in setup                    # not yet priced
    home = c.get(f"/org/{org['slug']}").get_data(as_text=True)
    assert event["join_code"] in home and "Continue setup" in home


def test_every_page_has_a_sketch_a_way_back_and_says_whose_view_it_is(app, monkeypatch):
    FakeGitHub(monkeypatch, runner=True)
    FakeModels(monkeypatch, {"FarmAssist": 9, "MediQueue": 6, "CampusCarbon": 8})
    c, token, org, slug = live_event(app)
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "ritika@judges.org", "name": "Ritika"})
    c.post(f"/org/{org['slug']}/e/{slug}/setup/judges", data={"csrf": token, "do": "assign", "email": "ritika@judges.org"})
    run_all("2026-12-05T10:00")
    for t in ("2026-12-06T09:20", "2026-12-06T09:22", "2026-12-06T09:24"):
        run_all(t, rounds=40)
    team = one("SELECT * FROM teams WHERE project_name = 'FarmAssist'")
    org_pages = {f"/org/{org['slug']}": "Your roles", f"/org/{org['slug']}/judges": "Your hackathons",
                 f"/org/{org['slug']}/e/{slug}/setup": "Your hackathons", f"/org/{org['slug']}/e/{slug}/setup/rounds": "Setup overview",
                 f"/org/{org['slug']}/e/{slug}/teams": "Your hackathons", f"/org/{org['slug']}/e/{slug}/t/{team['slug']}": "All teams",
                 f"/org/{org['slug']}/e/{slug}/results": "All teams"}
    for url, back in org_pages.items():
        page = c.get(url).get_data(as_text=True)
        assert 'class="page-art art-' in page, url
        assert "Organizer view" in page, url
        if back:
            assert f'class="back"' in page and back in page, url
    judge = app.test_client()
    sign_in(judge, "ritika@judges.org", "Ritika")
    page = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Judge view" in page and "How judging works" in page and "art/angel-relief.webp" in page
    page = judge.get(f"/judge/{slug}/t/{team['slug']}").get_data(as_text=True)
    assert "Judge view" in page and "The ranking" in page and f'href="/judge/{slug}#team-{team['slug']}"' in page and "art/guardian.webp" in page
    for url in ("/", "/login"):
        assert 'class="page-art' in app.test_client().get(url).get_data(as_text=True)


def test_the_wayfinding_table_only_uses_real_sketches_and_routes(app):
    assert set(ARTS) == {"herald", "guardian", "angel-relief", "wing", "seal", "emblem"}
    endpoints = {r.endpoint for r in app.url_map.iter_rules()}
    for endpoint, (art, _role, _label, _url) in PLACES.items():
        assert endpoint in endpoints, endpoint
        assert art in ARTS
    assert place("setup_page", {"slug": "o", "event_slug": "e", "section": "rounds"})["back"] == {"label": "Setup overview", "url": "/org/o/e/e/setup"}
    assert place(None, {})["art"] == "emblem"                                   # error pages still get a sketch and a way home


def test_end_it_now_is_a_laptop_only_founder_button(app, monkeypatch):
    FakeGitHub(monkeypatch, runner=False)
    FakeModels(monkeypatch, {"FarmAssist": 9, "MediQueue": 6, "CampusCarbon": 8})
    c, token, org, slug = live_event(app)
    event = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert c.post(f"/founders/events/{event['id']}/end-now", data={"csrf": token}).status_code in (403, 404)     # organizers cannot
    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    assert "End it now (test)" in founder.get("/founders/events").get_data(as_text=True)
    remote = founder.post(f"/founders/events/{event['id']}/end-now", data={"csrf": ftoken}, base_url="http://arbiter.example.com")
    assert remote.status_code in (403, 404)                                   # never anywhere but this laptop
    from arbiter import auth
    with app.test_request_context("/", base_url="http://arbiter.example.com"):
        assert not auth.dev_login_allowed()
    assert one("SELECT status FROM events WHERE slug = ?", (slug,))["status"] == "ready"
    founder.post(f"/founders/events/{event['id']}/end-now", data={"csrf": ftoken})
    event = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert event["status"] == "judging"
    deadlines = {p["deadline"] for p in DB().all("SELECT deadline FROM phases WHERE event_id = ?", (event["id"],))}
    assert all(d <= event["ends_at"] for d in deadlines)
    assert DB().value("SELECT COUNT(*) AS n FROM jobs WHERE event_id = ? AND kind = 'facts'", (event["id"],), 0) >= 1


def test_a_private_repository_reaches_the_runner_by_a_short_lived_link(app, monkeypatch):
    fake = FakeGitHub(monkeypatch, runner=True)
    FakeModels(monkeypatch, {"FarmAssist": 9, "MediQueue": 6, "CampusCarbon": 8})
    monkeypatch.setattr(github, "repo_info", lambda o, r: {"private": True, "default_branch": "main", "created_at": "2026-12-01T09:00:00Z",
                                                            "pushed_at": "", "size_kb": 50, "fork": False, "parent": "", "language": "JavaScript"})
    asked = []
    monkeypatch.setattr(github, "code_download_url", lambda o, r, ref: asked.append((o, r, ref)) or "https://codeload.example/x?token=short")
    deleted = []
    monkeypatch.setattr(github, "delete_check_logs", lambda run_id: deleted.append(run_id))
    c, token, org, slug = live_event(app)
    run_all("2026-12-05T10:00")
    for t in ("2026-12-06T09:20", "2026-12-06T09:22", "2026-12-06T09:24"):
        run_all(t, rounds=40)
    assert deleted and set(deleted) == {7}                                    # the run's log (with the link) is removed
    assert fake.dispatched and all(d["code_url"] == "https://codeload.example/x?token=short" for d in fake.dispatched)
    assert asked and all(len(a[2]) == 40 for a in asked)                        # the frozen commit, never a branch name


def test_the_runner_workflow_fetches_private_code_without_any_stored_token():
    from arbiter.runner import WORKFLOW
    assert "code_url:" in WORKFLOW and 'curl -sSfL "$CODE_URL"' in WORKFLOW
    clone_step = WORKFLOW.split("the team's code at the frozen commit")[1].split("- name:")[0]
    assert "CODE_URL: ${{ inputs.code_url }}" in clone_step                   # only this step sees the link
    assert "${{ secrets" not in WORKFLOW


# ---------------------------------------------------------------- join codes reach students by email at sign-in
def ready_event(app, name="Spring Hack"):
    c, token, org = approved_org(app)
    c.post(f"/org/{org['slug']}/events", data={"csrf": token, "name": name})
    d = DB()
    d.run("UPDATE events SET status = 'ready' WHERE name = ?", (name,))
    d.commit()
    return c, token, org, d.one("SELECT * FROM events WHERE name = ?", (name,))


def codes_sent_to(email):
    return DB().all("SELECT * FROM outbox WHERE kind = 'join_code' AND to_email = ?", (email,))


def test_a_student_gets_every_open_hackathons_code_by_email_when_signing_in(app):
    c, token, org, event = ready_event(app)
    s = app.test_client()
    sign_in(s, "riya@student.edu", "Riya Sharma")
    mails = codes_sent_to("riya@student.edu")
    assert len(mails) == 1 and event["join_code"] in mails[0]["subject"] and event["join_code"] in mails[0]["body"]
    assert f"/e/{event['slug']}" in mails[0]["body"] and mails[0]["body"].startswith("Hello Riya,")
    welcome = s.get("/welcome").get_data(as_text=True)
    assert event["name"] in welcome and event["join_code"] in welcome and "emailed you these codes" in welcome
    sign_in(app.test_client(), "riya@student.edu")
    assert len(codes_sent_to("riya@student.edu")) == 1                    # never the same code twice


def test_founders_organizers_and_judges_do_not_get_student_codes(app):
    c, token, org, event = ready_event(app)
    for email in ("founder@arbiter.test", "owner@college.edu", "asha@judges.org", "vikram@judges.org"):
        sign_in(app.test_client(), email)
        assert codes_sent_to(email) == [], email
    assert "Join</button>" not in c.get("/welcome").get_data(as_text=True)


def test_only_open_hackathons_and_never_ones_the_student_is_already_in(app):
    c, token, org, event = ready_event(app)
    d = DB()
    d.run("UPDATE events SET status = 'draft' WHERE id = ?", (event["id"],))
    d.commit()
    sign_in(app.test_client(), "early@student.edu")
    assert codes_sent_to("early@student.edu") == []                       # not open for teams yet
    d.run("UPDATE events SET status = 'live' WHERE id = ?", (event["id"],))
    d.commit()
    s = app.test_client()
    stoken = sign_in(s, "early@student.edu")
    assert len(codes_sent_to("early@student.edu")) == 1                   # next sign-in, once it is open
    s.post(f"/e/{event['slug']}/join", data={"csrf": stoken, "do": "create", "name": "Team A", "github": ""})
    assert people.open_hackathons(DB(), DB().one("SELECT * FROM users WHERE email = 'early@student.edu'")) == []


def test_an_organizer_can_make_a_hackathon_invite_only(app):
    c, token, org, event = ready_event(app)
    setup = c.get(f"/org/{org['slug']}/e/{event['slug']}/setup").get_data(as_text=True)
    assert "Sent automatically." in setup and "Stop emailing it" in setup
    c.post(f"/org/{org['slug']}/e/{event['slug']}/open-join", data={"csrf": token, "open_join": "0"})
    assert "Only by hand." in c.get(f"/org/{org['slug']}/e/{event['slug']}/setup").get_data(as_text=True)
    sign_in(app.test_client(), "quiet@student.edu")
    assert codes_sent_to("quiet@student.edu") == []
    other = app.test_client()
    sign_in(other, "stranger@other.org")
    assert other.post(f"/org/{org['slug']}/e/{event['slug']}/open-join", data={"csrf": "x", "open_join": "1"}).status_code in (403, 404)


def test_sign_out_shows_on_phones():
    """Found in the 23 Nov live test: on a narrow screen the sign-out button was hidden, so people could not switch accounts."""
    import pathlib, re
    css = (pathlib.Path(__file__).resolve().parents[1] / "arbiter" / "static" / "arbiter.css").read_text(encoding="utf-8")
    for block in re.findall(r"@media \(max-width:\d+px\)\{(.*?)\n\}", css, re.S):
        assert not re.search(r"\.who\{[^}]*display:none", block), "the sign-out box must stay visible on small screens"
