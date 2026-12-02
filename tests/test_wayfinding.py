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
    assert "Copy the code" in setup and "Copy the invitation" in setup and f"/e/{event['slug']}" in setup
    assert "WhatsApp" not in setup and "wa.me" not in setup                    # 27 Nov: copy, no WhatsApp button
    assert "Only people you give this code to can create a team" in setup       # 27 Nov: never emailed to everyone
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
        assert 'class="rail"' in page and "page-art" not in page, url              # 30 Nov: the icon rail; page drawings dropped
        assert "Organizer view" in page, url
        if back:
            assert f'class="back"' in page and back in page, url
    judge = app.test_client()
    sign_in(judge, "ritika@judges.org", "Ritika")
    page = judge.get(f"/judge/{slug}").get_data(as_text=True)
    assert "Judge view" in page and "What Arbiter did before you arrived" in page and 'class="rail"' in page
    page = judge.get(f"/judge/{slug}/t/{team['slug']}").get_data(as_text=True)
    assert "Judge view" in page and "The ranking" in page and f'href="/judge/{slug}#team-{team['slug']}"' in page and "art/emblem.webp" not in page
    for url in ("/", "/login"):
        assert 'class="mark' in app.test_client().get(url).get_data(as_text=True)          # first-look pages: mark B


def test_the_wayfinding_table_only_uses_real_sketches_and_routes(app):
    assert set(ARTS) == {"arbiter", "wing", "seal", "emblem"}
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
    assert fake.dispatched and all(t["code"] == "https://codeload.example/x?token=short" for d in fake.dispatched for t in d["teams"])
    assert asked and all(len(a[2]) == 40 for a in asked)                        # the frozen commit, never a branch name


def test_the_runner_workflow_fetches_private_code_without_any_stored_token():
    from arbiter.runner import BATCH_SCRIPT, WORKFLOW
    assert "teams:" in WORKFLOW and "code_url:" in WORKFLOW                    # several teams, and the older one-team form
    fetch_step = WORKFLOW.split("the teams' code at their frozen commits")[1].split("- name:")[0]
    assert "TEAMS_JSON: ${{ inputs.teams }}" in fetch_step and "CODE_URL: ${{ inputs.code_url }}" in fetch_step
    for step in WORKFLOW.split("\n      - ")[1:]:                              # team data reaches commands only as env vars
        if "run:" in step:
            assert "${{ inputs" not in step.split("run:", 1)[1], step[:60]
    assert "shell=True" not in BATCH_SCRIPT and 'filter="data"' in BATCH_SCRIPT   # no shell; a tarball can't write outside its folder
    assert "${{ secrets" not in WORKFLOW


# ---------------------------------------------------------------- join codes reach students by email at sign-in
def ready_event(app, name="Spring Hack"):
    c, token, org = approved_org(app)
    c.post(f"/org/{org['slug']}/events", data={"csrf": token, "name": name})
    d = DB()
    d.run("UPDATE events SET status = 'ready' WHERE name = ?", (name,))
    d.commit()
    return c, token, org, d.one("SELECT * FROM events WHERE name = ?", (name,))


def test_a_student_sees_only_a_code_box_never_other_hackathons(app):
    """27 Nov: no hackathon is listed or emailed to students; the organizer gives each registered team the code."""
    c, token, org, event = ready_event(app)
    s = app.test_client()
    sign_in(s, "riya@student.edu", "Riya Sharma")
    welcome = s.get("/welcome").get_data(as_text=True)
    assert event["name"] not in welcome and event["join_code"] not in welcome and "Hackathon code" in welcome
    assert DB().all("SELECT * FROM outbox WHERE kind = 'join_code'") == []
    setup = c.get(f"/org/{org['slug']}/e/{event['slug']}/setup").get_data(as_text=True)
    assert "Only people you give this code to can create a team" in setup and "Make it invite-only" not in setup


def test_sign_out_shows_on_phones():
    """Found in the 23 Nov live test: on a narrow screen the sign-out button was hidden, so people could not switch accounts."""
    import pathlib, re
    css = (pathlib.Path(__file__).resolve().parents[1] / "arbiter" / "static" / "arbiter.css").read_text(encoding="utf-8")
    for block in re.findall(r"@media \(max-width:\d+px\)\{(.*?)\n\}", css, re.S):
        assert not re.search(r"\.who\{[^}]*display:none", block), "the sign-out box must stay visible on small screens"


def test_teams_sharing_a_github_machine_are_walled_off_from_each_other():
    """2 Dec (security review): teams compete; one team's install scripts or tests must never read another team's code,
    private-repository link or results. Each runs as its own user, in a private folder, with a clean environment."""
    from arbiter.runner import BATCH_SCRIPT
    check = BATCH_SCRIPT.split('elif mode == "check":')[1].split('elif mode == "wait":')[0]
    assert '"sudo", "-n", "-u", user' in check and '"env", "-i"' in check          # its own user, an empty environment
    assert "{**os.environ" not in check and "TEAMS_JSON" not in check              # no team list, no private links
    assert '"chmod", "750", home' in check and '"pkill", "-KILL", "-u"' in check     # a private folder; nothing left running
    assert 'sudo("chmod", "700", os.path.expanduser("~"))' in check                  # GitHub's event.json holds the links
    assert "TMPDIR=" in check and "umask 077" in check                               # no shared temp files
    assert '"sudo", "-n", "-u", f"arb{i}", "sh", "-c"' in check and "json.loads(data)" in check   # read as the team, never as root
    assert 'test -f "$1" && test ! -L "$1"' in check and "timeout=10" in check     # a pipe or a link can't stall or redirect it
    assert '"sudo", "-n", "cat"' not in check and '"cp", "-a", f"/srv/arb/{i}/out' not in check
    assert 'sudo("chown", f"root:{user}", home)' in check and "/etc/cron.deny" in check and '"pgrep", "-u"' in check

