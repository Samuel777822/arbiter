"""1 Dec (boss): the organizer decides when judging starts (organizers accept late work); a team checked late is never
treated worse than the others."""
import json

from arbiter import engine
from arbiter.db import DB
from tests.test_engine import FakeGitHub, FakeModels, all_, live_event, one, run_all


def test_at_the_deadline_arbiter_emails_and_waits_for_the_organizer(app, monkeypatch):
    monkeypatch.setattr(engine, "AUTO_START_JUDGING", False)
    gh = FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app)
    run_all("2026-12-05T10:00")
    run_all("2026-12-06T09:20", rounds=20)                                  # well past the deadline (09:00)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert e["status"] == "live" and not json.loads(e["settings"]).get("judging_started")   # nothing judged yet
    mails = all_("SELECT * FROM outbox WHERE kind = 'deadline_passed'")
    assert any(f"/org/{org['slug']}/e/{slug}/judging" in m["body"] for m in mails)        # the organizer's link
    run_all("2026-12-06T09:40", rounds=20)
    assert len(all_("SELECT * FROM outbox WHERE kind = 'deadline_passed'")) == len(mails)    # once, not every tick

    page = c.get(f"/org/{org['slug']}/e/{slug}/judging").get_data(as_text=True)
    assert "Start judging now" in page and "The code at the deadline" in page and "The latest code, late changes included" in page
    assert "Who has submitted" in page and "FarmAssist" in page
    r = c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token, "confirm": "yes", "code": "latest"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/progress/{slug}")
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert e["status"] == "judging" and json.loads(e["settings"])["judge_code"] == "latest"
    d = DB()
    try:
        team = d.one("SELECT * FROM teams WHERE event_id = ? AND project_name = 'FarmAssist'", (e["id"],))
        _s, _r, _rb, _tb, fb = engine._inputs(d, e, team)
    finally:
        d.close()
    assert "do not count them as breaking the rules" in fb                 # late changes were allowed for everyone

    # a push made AFTER the organizer pressed Start (09:20 = 03:50 UTC) is never judged, however late the team's job runs
    gh.commit_list.insert(0, {"sha": "c9" * 20, "author_login": "ananya-r", "author_email": "", "date": "2026-12-06T05:00:00Z",
                              "message": "sneaky late push"})
    run_all("2026-12-06T10:40", rounds=60)
    repo = json.loads(one("SELECT data FROM facts WHERE team_id = ? AND kind = 'repo'", (team["id"],))["data"])
    assert repo["sha"] == "c3" * 20


def test_a_team_checked_late_still_gets_its_place_and_its_deep_review(app, monkeypatch):
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch, {"FarmAssist": 9, "MediQueue": 6, "CampusCarbon": 8})
    c, token, org, slug = live_event(app)
    event = one("SELECT * FROM events WHERE slug = ?", (slug,))
    run_all("2026-12-05T10:00")
    from arbiter import clock
    clock.set_now(clock.to_utc("2026-12-06T09:03"))
    d = DB()
    try:
        engine.tick(d)
        best = d.one("SELECT id FROM teams WHERE project_name = 'FarmAssist'")["id"]       # the best team is the one that hangs
        d.run("UPDATE jobs SET status = 'running', lease_until = '2099-01-01T00:00:00+00:00' WHERE team_id = ? AND kind = 'facts'", (best,))
        d.commit()
        while engine.run_due(d):
            pass
    finally:
        d.close()
    run_all("2026-12-06T09:22", rounds=40)                                   # the clock ranks the other two
    assert best not in {r["team_id"] for r in all_("SELECT team_id FROM ranking WHERE event_id = ?", (event["id"],))}

    d = DB()                                                                  # the hung worker comes back
    try:
        d.run("UPDATE jobs SET status = 'queued', lease_until = '', run_at = '2026-01-01T00:00:00+00:00' WHERE team_id = ? AND kind = 'facts'", (best,))
        d.commit()
    finally:
        d.close()
    run_all("2026-12-06T09:30", rounds=60)
    row = one("SELECT * FROM ranking WHERE event_id = ? AND team_id = ?", (event["id"], best))
    assert row and row["deep"] == 1 and row["ai_rank"] == 1                  # its fair place: first, in the deep-review group
    assert one("SELECT 1 AS x FROM reports WHERE team_id = ? AND kind = 'deep'", (best,))   # and the same closer look
    assert one("SELECT 1 AS x FROM jobs WHERE team_id = ? AND kind = 'write'", (best,))     # and its write-up for the judges


def test_a_team_arbiter_could_not_check_is_said_plainly_with_everything_it_submitted(app, monkeypatch):
    FakeGitHub(monkeypatch)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app)
    run_all("2026-12-05T10:00")
    for t in ("2026-12-06T09:20", "2026-12-06T09:22", "2026-12-06T09:24"):
        run_all(t, rounds=40)
    team = one("SELECT * FROM teams WHERE project_name = 'MediQueue'")
    d = DB()
    try:
        engine._after_failure(d, {"team_id": team["id"], "event_id": team["event_id"], "kind": "review",
                                  "last_error": "AIUnavailable: no model answered"})
        d.commit()
    finally:
        d.close()
    page = c.get(f"/judge/{slug}/t/{team['slug']}").get_data(as_text=True)
    assert "Check this team yourself" in page and "The AI service did not answer." in page and "will try again" not in page
    assert 'class="gauge' not in page                                      # no 0/100 that looks like a verdict
    assert "Everything they submitted" in page and "Their one line" in page and "Not answered" in page
    assert team["repo_url"] in page and "Their code on GitHub" in page
    room = c.get(f"/judge/{slug}").get_data(as_text=True)
    assert "couldn" in room and "look yourself" in room


def test_certificate_codes_are_unguessable_and_one_guesser_never_locks_out_everyone(app):
    from arbiter import cards
    codes = {cards.new_code() for _ in range(2000)}
    assert len(codes) == 2000 and all(len(c) == 18 and c.count("-") == 3 for c in codes)   # ARB-XXXX-XXXX-XXXX: 60 bits
    guesser, checker = app.test_client(), app.test_client()
    for i in range(60):
        guesser.get(f"/c/ARB-GUES-SING-{i:04d}", headers={"X-Forwarded-For": "10.0.0.1"})
    assert guesser.get("/c/ARB-GUES-SING-9999", headers={"X-Forwarded-For": "10.0.0.1"}).status_code == 429
    assert checker.get("/c/ARB-REAL-CHEK-0000", headers={"X-Forwarded-For": "10.0.0.2"}).status_code == 404  # others unaffected



def test_a_visitor_cannot_choose_the_address_they_are_counted_by(app):
    from arbiter import limits
    with app.test_request_context("/", headers={"CF-Connecting-IP": "9.9.9.9", "X-Forwarded-For": "6.6.6.6, 203.0.113.7"}):
        assert limits.client_ip() == "203.0.113.7"            # not from Cloudflare: the forged headers are ignored
    with app.test_request_context("/", headers={"CF-Connecting-IP": "9.9.9.9", "X-Forwarded-For": "9.9.9.9, 172.70.1.2"}):
        assert limits.client_ip() == "9.9.9.9"                # through Cloudflare (172.64.0.0/13): its header is believed
    with app.test_request_context("/", headers={"CF-Connecting-IP": "9.9.9.9", "X-Forwarded-For": "9.9.9.9, 172.70.1.2, 10.4.0.9"}):
        assert limits.client_ip() == "9.9.9.9"                # the host's own internal proxy at the end is skipped
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "198.51.100.4"}):
        assert limits.client_ip() == "198.51.100.4"           # no proxy at all: the socket's address
