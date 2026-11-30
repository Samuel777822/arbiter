"""Step 1, foundations: the database, signing in, roles and who may see what."""
import os

import pytest

from arbiter import people
from arbiter.db import DB, init_db
from tests.conftest import csrf_of, sign_in

ALL_TABLES = {"users", "organizations", "org_members", "org_judges", "org_invites", "outbox", "events", "event_judges", "tracks", "problem_statements", "criteria",
              "prizes", "phases", "form_fields", "teams", "team_members", "submissions", "answers", "attachments", "commits",
              "agent_runs", "reports", "checks", "shortlist", "judge_scores", "quotes", "payments", "announcements", "reviews",
              "audit_log"}

sqlite_only = pytest.mark.skipif(bool(os.getenv("ARBITER_TEST_DATABASE_URL")), reason="checks SQLite itself")


@sqlite_only
def test_every_table_exists_and_creating_them_twice_is_safe(app):
    init_db()                                                     # second run must not fail or duplicate anything
    d = DB()
    names = {r["name"] for r in d.all("SELECT name FROM sqlite_master WHERE type = 'table'")}
    d.close()
    assert ALL_TABLES <= names


def test_public_pages_are_calm_and_the_test_sign_in_is_only_for_localhost(client, app):
    home = client.get("/arbiter").get_data(as_text=True)
    assert "Every project, read." in home and "art/mark.svg" in home and "SpaceGrotesk.woff2" in home and 'class="bh bh-arbiter' in home
    assert "Pinyon" not in home                                   # no hard-to-read script font
    assert "Test sign-in" in client.get("/login").get_data(as_text=True)
    remote = client.get("/login", base_url="http://arbiter.agentdaemon.xyz").get_data(as_text=True)
    assert "Test sign-in" not in remote
    from arbiter import auth
    with app.test_request_context("/dev-login", base_url="http://arbiter.agentdaemon.xyz"):
        assert not auth.dev_login_allowed()                                      # the real site: never
    with app.test_request_context("/dev-login", base_url="http://localhost:8800"):
        assert auth.dev_login_allowed()
    app.config["PRODUCTION"] = True
    with app.test_request_context("/dev-login", base_url="http://localhost:8800"):
        assert not auth.dev_login_allowed()                                      # production, even on localhost: never


def test_every_form_needs_its_token(client):
    assert client.post("/dev-login", data={"email": "a@b.c"}).status_code == 403
    sign_in(client, "a@b.c")
    assert client.post("/organizations", data={"name": "Club"}).status_code == 403


def test_a_new_person_lands_on_welcome_and_an_organizer_waits_for_approval(client, db):
    token = sign_in(client, "org@college.edu", "Asha Rao")
    assert client.get("/home").headers["Location"].endswith("/welcome")
    resp = client.post("/organizations", data={"csrf": token, "name": "BMSCE Coding Club", "kind": "college", "phone": "+91 90000 00000", "judges": "Ada Judge, ada@judges.org"})
    assert resp.headers["Location"].endswith("/org/bmsce-coding-club")
    page = client.get("/org/bmsce-coding-club").get_data(as_text=True)
    assert "waiting for approval" in page and "+91 90000 00000" in page
    assert client.post("/org/bmsce-coding-club/events", data={"csrf": token, "name": "CodeFest"}).status_code == 403


def test_founders_see_everything_approve_organizers_and_nobody_else_can(client, app):
    token = sign_in(client, "org@college.edu")
    client.post("/organizations", data={"csrf": token, "name": "BMSCE Coding Club", "kind": "college", "judges": "ada@judges.org"})
    assert client.get("/founders").status_code == 404                 # not a founder: the page does not exist for them

    founder = app.test_client()
    ftoken = sign_in(founder, "founder@arbiter.test")
    assert founder.get("/home").headers["Location"].endswith("/founders")
    page = founder.get("/founders").get_data(as_text=True)
    assert "BMSCE Coding Club" in page and "org@college.edu" in page and "Waiting for approval" in page and "Approve BMSCE Coding Club?" in page
    org_id = DB().one("SELECT id FROM organizations WHERE slug = 'bmsce-coding-club'")["id"]
    founder.post(f"/founders/org/{org_id}/status", data={"csrf": ftoken, "status": "approved"})
    assert DB().one("SELECT status FROM organizations WHERE id = ?", (org_id,))["status"] == "approved"

    resp = client.post("/org/bmsce-coding-club/events", data={"csrf": token, "name": "CodeFest 2026"})
    assert resp.headers["Location"].endswith("/org/bmsce-coding-club/e/codefest-2026/setup")
    assert "CodeFest 2026" in client.get("/org/bmsce-coding-club").get_data(as_text=True)


def _approved_org_with_event(app, email, org_name, event_name):
    c = app.test_client()
    token = sign_in(c, email)
    c.post("/organizations", data={"csrf": token, "name": org_name, "kind": "college", "judges": "ada@judges.org"})
    d = DB()
    org = d.one("SELECT * FROM organizations WHERE name = ?", (org_name,))
    people.set_org_status(d, org["id"], "approved", "founder@arbiter.test")
    d.commit()
    d.close()
    c.post(f"/org/{org['slug']}/events", data={"csrf": token, "name": event_name})
    return c, token, org


def add_judge(client, token, org, event_slug, email, name=""):
    """The organizer adds a judge to the organization's list, then assigns them to the hackathon."""
    client.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": email, "name": name})
    client.post(f"/org/{org['slug']}/e/{event_slug}/setup/judges", data={"csrf": token, "do": "assign", "email": email.lower()})


def test_one_organization_never_sees_another(app):
    a, atoken, org_a = _approved_org_with_event(app, "a@one.edu", "College One", "Hack One")
    b, btoken, org_b = _approved_org_with_event(app, "b@two.edu", "College Two", "Hack Two")
    assert a.get(f"/org/{org_b['slug']}").status_code == 404
    assert a.get(f"/org/{org_b['slug']}/e/hack-two").status_code == 404
    assert a.get(f"/org/{org_a['slug']}/e/hack-two").status_code == 404           # another org's event under my own org
    assert a.post(f"/org/{org_b['slug']}/e/hack-two/setup/judges", data={"csrf": atoken, "do": "assign", "email": "x@y.z"}).status_code == 404
    assert a.post(f"/org/{org_b['slug']}/judges", data={"csrf": atoken, "email": "x@y.z"}).status_code == 404
    assert a.post(f"/org/{org_b['slug']}/events", data={"csrf": atoken, "name": "Sneaky"}).status_code == 404
    assert "Hack Two" not in a.get(f"/org/{org_a['slug']}").get_data(as_text=True)


def test_a_judge_invited_by_email_lands_in_the_judging_room_of_that_event_only(app):
    org_client, token, org = _approved_org_with_event(app, "a@one.edu", "College One", "Hack One")
    _approved_org_with_event(app, "b@two.edu", "College Two", "Hack Two")
    add_judge(org_client, token, org, "hack-one", "Ritika@Judges.org", "Ritika Kapoor")
    judge = app.test_client()
    sign_in(judge, "ritika@judges.org", "Ritika Kapoor")
    assert judge.get("/home").headers["Location"].endswith("/judge/hack-one")
    room = judge.get("/judge/hack-one").get_data(as_text=True)
    assert "Welcome," in room and "Ritika" in room and "choice is always yours" in room
    assert judge.get("/judge/hack-two").status_code == 404
    assert judge.get(f"/org/{org['slug']}").status_code == 404                     # a judge is not an organizer


def test_someone_with_several_roles_chooses_where_to_go(app):
    org_client, token, org = _approved_org_with_event(app, "a@one.edu", "College One", "Hack One")
    add_judge(org_client, token, org, "hack-one", "a@one.edu")
    assert org_client.get("/home").headers["Location"].endswith("/choose")
    page = org_client.get("/choose").get_data(as_text=True)
    assert "College One" in page and "Hack One" in page and "Organizer" in page and "Judge" in page


def test_suspending_an_organization_closes_its_judging_room(app):
    org_client, token, org = _approved_org_with_event(app, "a@one.edu", "College One", "Hack One")
    add_judge(org_client, token, org, "hack-one", "j@x.org")
    judge = app.test_client()
    sign_in(judge, "j@x.org")
    assert judge.get("/judge/hack-one").status_code == 200
    d = DB()
    people.set_org_status(d, org["id"], "suspended", "founder@arbiter.test")
    d.commit()
    d.close()
    assert judge.get("/judge/hack-one").status_code == 404


def test_join_codes_are_easy_to_type_and_unknown_codes_are_explained(app):
    org_client, token, org = _approved_org_with_event(app, "a@one.edu", "College One", "Hack One")
    code = DB().one("SELECT join_code FROM events WHERE slug = 'hack-one'")["join_code"]
    assert len(code) == 8 and not set(code) & set("01OI")
    student = app.test_client()
    stoken = sign_in(student, "kid@college.edu")
    page = student.post("/join", data={"csrf": stoken, "code": code.lower()}, follow_redirects=True).get_data(as_text=True)
    assert "Join Hack One" in page
    resp = student.post("/join", data={"csrf": stoken, "code": "NOPE1234"}, follow_redirects=True)
    assert "was not found" in resp.get_data(as_text=True)


def test_next_after_sign_in_never_leaves_the_site(client):
    token = csrf_of(client)
    resp = client.post("/dev-login", data={"csrf": token, "email": "a@b.c", "next": "//evil.example/steal"})
    assert resp.headers["Location"] == "/home"


def test_production_refuses_to_start_without_a_strong_secret(monkeypatch):
    import pytest
    from arbiter import create_app
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "short")
    with pytest.raises(RuntimeError):
        create_app()
