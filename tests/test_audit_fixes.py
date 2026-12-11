"""11 Dec: fixes from the 200-team audit (Arbiter_200-team_audit_2026-12-09). Each test names the bug it pins down."""
from arbiter.views.org_event import safe_cell


def test_csv_cells_that_look_like_formulas_stay_text():                  # BUG-014
    assert safe_cell('=HYPERLINK("http://evil","Click")') == '\'=HYPERLINK("http://evil","Click")'
    assert safe_cell("+91 phone") == "'+91 phone" and safe_cell("@team") == "'@team" and safe_cell("\tx") == "'\tx"
    assert safe_cell("-5") == "-5" and safe_cell(87) == 87 and safe_cell("FarmAssist") == "FarmAssist" and safe_cell("") == ""


def test_favicon_goes_to_the_mark(client):                                # BUG-024
    resp = client.get("/favicon.ico")
    assert resp.status_code == 301 and resp.headers["Location"].endswith("/static/art/mark.svg?v=1")


def test_the_support_widget_and_analytics_stay_off_outside_production(client):     # BUG-025
    page = client.get("/").get_data(as_text=True)
    assert "support-widget.js" not in page and "analytics/collect" not in page


def test_page_timings_are_hidden_from_the_public_in_production(app, client, monkeypatch):   # BUG-023
    assert "Server-Timing" in client.get("/").headers                     # on a laptop we measure every page
    from arbiter import create_app
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    prod = create_app({"TESTING": True}).test_client()        # the app reads APP_ENV once, when it starts
    monkeypatch.delenv("APP_ENV")                              # ...so the page can still use the test's SQLite database
    assert "Server-Timing" not in prod.get("/").headers


def test_start_judging_confirmation_is_not_shadowed_by_a_field():        # BUG-017
    from pathlib import Path
    for path in Path("arbiter/templates").rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert "return confirm(" not in text, f"{path}: use window.confirm (a form field named confirm shadows it)"


# ---------------------------------------------------------------- the transactional outbox (BUG-002, 003, 011, 019, 029)
class FakeBrevo:
    def __init__(self, monkeypatch, codes=(201,)):
        from arbiter import mail
        self.codes, self.posts = list(codes), []
        monkeypatch.setenv("BREVO_API_KEY", "test-key")
        monkeypatch.setenv("EMAIL_FROM", "arbiter@test.example")
        monkeypatch.setattr(mail, "INLINE", True)                   # deliver at commit, in this thread
        monkeypatch.setattr(mail.httpx, "post", self.post)

    def post(self, url, **kw):
        import httpx
        self.posts.append(kw["json"]["to"][0]["email"])
        code = self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]
        return httpx.Response(code, json={"messageId": "m1"} if code < 300 else {"message": "no"}, request=httpx.Request("POST", url))


def _row(oid):
    from arbiter.db import DB
    d = DB()
    try:
        return d.one("SELECT * FROM outbox WHERE id = ?", (oid,))
    finally:
        d.close()


def test_an_email_goes_only_after_its_transaction_commits(app, monkeypatch):
    from arbiter import mail
    from arbiter.db import DB
    brevo = FakeBrevo(monkeypatch)
    d = DB()
    gone = mail.send(d, "a@x.org", "Hi", "Body", kind="t")
    d.rollback()                                                    # the action failed: nobody is told it happened
    kept = mail.send(d, "b@x.org", "Hi", "Body", kind="t")
    assert brevo.posts == []                                        # nothing is sent while the transaction is open
    d.commit()
    d.close()
    assert brevo.posts == ["b@x.org"] and _row(kept["id"])["status"] == "sent" and _row(gone["id"]) is None


def test_a_failed_email_is_tried_again_and_a_bad_address_is_not(app, monkeypatch):
    from arbiter import mail
    from arbiter.db import DB
    brevo = FakeBrevo(monkeypatch, codes=(503, 201))
    d = DB()
    m = mail.send(d, "c@x.org", "Hi", "Body", kind="t")
    d.commit()
    row = _row(m["id"])
    assert row["status"] == "failed" and row["attempts"] == 1 and row["next_try_at"]            # Brevo busy: try again later
    assert mail.pending(d) and mail.progress(d, "", ("t",))["going"] == 1
    d.run("UPDATE outbox SET next_try_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (m["id"],))  # the retry is due
    d.commit()
    mail.deliver_soon(mail.due(d))
    assert _row(m["id"])["status"] == "sent" and brevo.posts == ["c@x.org", "c@x.org"]
    brevo.codes = [400]
    bad = mail.send(d, "nobody@", "Hi", "Body", kind="t")
    d.commit()
    assert _row(bad["id"])["status"] == "failed" and _row(bad["id"])["next_try_at"] == ""          # never better: no retry
    assert mail.progress(d, "", ("t",)) == {"sent": 1, "going": 0, "failed": 1, "total": 2}
    d.close()


def test_one_email_per_key_even_when_sent_twice(app, monkeypatch):
    from arbiter import mail
    from arbiter.db import DB
    brevo = FakeBrevo(monkeypatch)
    d = DB()
    assert mail.send(d, "d@x.org", "Hi", "B", dedupe="k1")["status"] == "queued"
    assert mail.send(d, "d@x.org", "Hi", "B", dedupe="k1")["status"] == "duplicate"
    letters = [{"to": f"p{i}@x.org", "subject": "S", "body": "B", "dedupe": f"r:{i}"} for i in range(3)]
    assert mail.send_many(d, letters + letters[:1]) == 3            # the same person twice in one batch: once
    d.commit()
    assert mail.send_many(d, letters) == 0                          # a second press: nobody twice
    d.commit()
    d.close()
    assert sorted(brevo.posts) == ["d@x.org", "p0@x.org", "p1@x.org", "p2@x.org"]


def test_a_sender_that_stopped_mid_send_is_not_resent_by_itself(app):
    from arbiter import mail
    from arbiter.db import DB
    d = DB()
    m = mail.send(d, "e@x.org", "Hi", "B")
    d.run("UPDATE outbox SET status = 'sending', next_try_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (m["id"],))
    d.commit()
    assert mail.due(d) == [] and _row(m["id"])["status"] == "failed" and "Interrupted" in _row(m["id"])["error"]
    assert not mail.pending(d)                                      # a stuck email never keeps the worker awake forever
    d.close()


def test_two_people_publishing_at_once_publish_once(app, monkeypatch):
    """BUG-019: the organizer and a judge press Publish with the same page open: the second press changes nothing."""
    from arbiter import student
    from arbiter.db import DB
    from tests.test_engine import live_event
    live_event(app, n_teams=1)                                      # a real hackathon, made through the setup pages
    d = DB()
    d.run("UPDATE events SET status = 'judging'")
    d.commit()
    ev = d.one("SELECT * FROM events LIMIT 1")
    org = d.one("SELECT * FROM organizations WHERE id = ?", (ev["org_id"],))
    d.close()
    a, b = DB(), DB()
    student.publish(a, dict(ev), org, "org@x.org", "organizer")
    a.commit()
    second = student.publish(b, dict(ev), org, "judge@x.org", "judge")   # its copy of the event still says 'judging'
    b.commit()
    a.close()
    b.close()
    assert second == (0, 0)
    d = DB()
    assert d.value("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'results_published'") == 1
    notices = d.all("SELECT to_email FROM outbox WHERE kind = 'results_published'")
    assert len(notices) == len({n["to_email"] for n in notices})
    d.close()


# ---------------------------------------------------------------- N+1 detector (BUG-010)
def _queries(client, path):
    import re
    resp = client.get(path)
    assert resp.status_code == 200, (path, resp.status_code)
    m = re.search(r'desc="(\d+) queries"', resp.headers.get("Server-Timing", ""))
    assert m, path
    return int(m.group(1))


def _judged(app, monkeypatch, n):
    from tests.conftest import sign_in
    from tests.test_engine import FakeGitHub, FakeModels, live_event, run_all
    FakeGitHub(monkeypatch, runner=True)
    FakeModels(monkeypatch)
    c, token, org, slug = live_event(app, n_teams=n)
    c.post(f"/org/{org['slug']}/judges", data={"csrf": token, "email": "ritika@judges.org", "name": "Ritika"})
    c.post(f"/org/{org['slug']}/e/{slug}/setup/judges", data={"csrf": token, "do": "assign", "email": "ritika@judges.org"})
    run_all("2026-12-05T10:00")
    for t in ("2026-12-06T09:20", "2026-12-06T09:22", "2026-12-06T09:24"):
        run_all(t, rounds=40)
    judge = app.test_client()
    sign_in(judge, "ritika@judges.org", "Ritika")
    base = f"/org/{org['slug']}/e/{slug}"
    return {"org teams": (c, f"{base}/teams"), "org results": (c, f"{base}/results"), "org export": (c, f"{base}/export.csv"),
            "judge room": (judge, f"/judge/{slug}"), "judge teams": (judge, f"/judge/{slug}/teams"),
            "judge flags": (judge, f"/judge/{slug}/flags"),
            "org leaderboard": (c, f"{base}/leaderboard"), "org certificates": (c, f"{base}/certificates"),
            "progress board": (c, f"/progress/{slug}"), "progress live": (c, f"/progress/{slug}/live")}


def test_heavy_pages_cost_the_same_queries_for_2_teams_or_5(app, tmp_path, monkeypatch):
    """A page that asks the database once per team (N+1) is fine on a laptop and 296 seconds for 200 teams across an ocean.
    Here every heavy page is built for 2 teams and for 5: the number of queries must not grow with the teams."""
    from arbiter import clock, limits
    from arbiter.db import init_db
    from tests.conftest import TEST_NOW
    counts = {}
    for n in (2, 5):
        monkeypatch.setenv("ARBITER_DB_PATH", str(tmp_path / f"n{n}.db"))     # a fresh database for each size
        init_db()
        limits.reset()
        clock.set_now(TEST_NOW)
        pages = _judged(app, monkeypatch, n)
        counts[n] = {name: _queries(client, path) for name, (client, path) in pages.items()}
    grew = {name: (counts[2][name], counts[5][name]) for name in counts[2] if counts[5][name] > counts[2][name]}
    assert not grew, f"queries grow with the number of teams (2 teams, 5 teams): {grew}"


# ---------------------------------------------------------------- races at the deadline (BUG-001, 006, 007)
def _ready_event(app):
    from tests.test_teams import ready_event
    return ready_event(app, team_max=2)


def test_a_double_click_on_create_team_makes_one_team(app, monkeypatch):
    """BUG-006: both clicks pass "are you in a team?" before either commits. Simulated here by a check that says no."""
    from arbiter import teams as tm
    from arbiter.db import DB
    c, token, org, slug, code = _ready_event(app)
    d = DB()
    event = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    user = d.one("SELECT * FROM users LIMIT 1")
    tm.create_team(d, event, user, name="Lumen")
    d.commit()
    monkeypatch.setattr(tm, "my_team", lambda db, e, u: None)            # the second click's stale view of the world
    for name in ("Lumen", "Lumen Two"):
        try:
            tm.create_team(d, event, user, name=name)
            raise AssertionError("a second team was made")
        except ValueError as e:
            assert "already" in str(e)
    d.commit()
    assert d.value("SELECT COUNT(*) AS n FROM teams WHERE event_id = ?", (event["id"],)) == 1
    assert d.value("SELECT COUNT(*) AS n FROM team_members WHERE user_id = ?", (user["id"],)) == 1
    d.close()


def test_joining_a_second_team_is_refused_by_the_database(app, monkeypatch):
    from arbiter import teams as tm
    from arbiter.db import DB, new_id, now
    c, token, org, slug, code = _ready_event(app)
    d = DB()
    event = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    a = {"id": new_id(), "email": "a@college.edu", "name": "A"}
    b = {"id": new_id(), "email": "b@college.edu", "name": "B"}
    for u in (a, b):
        d.insert("users", {**u, "created_at": now()})
    t1 = tm.create_team(d, event, a, name="One")
    tm.create_team(d, event, b, name="Two")
    d.commit()
    monkeypatch.setattr(tm, "my_team", lambda db, e, u: None)
    try:
        tm.join_team(d, event, b, t1["invite_code"])
        raise AssertionError("joined a second team")
    except ValueError as e:
        assert "already in a team" in str(e)
    d.commit()
    assert d.value("SELECT COUNT(*) AS n FROM team_members WHERE user_id = ?", (b["id"],)) == 1
    d.close()


def test_answers_are_upserted(app):
    """BUG-001: saving the same answer twice (two teammates) is an update, never a primary-key error."""
    from arbiter.db import DB, now
    d = DB()
    d.run("PRAGMA foreign_keys = OFF")                                  # a bare unit check: no submission or field rows
    for value in ("first", "second"):
        d.run("INSERT INTO answers (submission_id, field_id, value, updated_at) VALUES (?, ?, ?, ?) "
              "ON CONFLICT (submission_id, field_id) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
              ("s1", "f1", value, now()))
    assert d.all("SELECT value FROM answers WHERE submission_id = 's1'") == [{"value": "second"}]
    d.rollback()
    d.close()


def test_a_unique_rule_already_broken_is_skipped_not_forced(app):
    """Deploying must never crash, or change data unasked, because old rows already break a new rule."""
    from arbiter import db as dbm
    d = dbm.DB()
    d.run("DROP INDEX idx_certs_once")
    for code in ("C1", "C2"):
        d.insert("certificates", {"code": code, "event_id": "e1", "team_id": "t1", "user_id": "u1", "name": "N", "award": "",
                                  "kind": "official", "created_at": dbm.now()})
    d.commit()
    d.close()
    dbm.init_db()                                                       # runs again, as on every deploy
    assert any("one certificate of each kind" in r for r in dbm.SKIPPED_RULES)
    d = dbm.DB()
    assert d.value("SELECT COUNT(*) AS n FROM certificates WHERE user_id = 'u1'") == 2        # nothing was deleted
    d.close()


# ---------------------------------------------------------------- fail fast (BUG-028) and the worker's connections (BUG-008)
def test_no_database_connection_gives_a_quick_busy_page(client, monkeypatch):
    from arbiter import db as dbm

    class PoolTimeout(Exception):                                       # what psycopg_pool raises after ARBITER_DB_WAIT seconds
        pass

    def no_connection(*a, **kw):
        raise PoolTimeout("couldn't get a connection after 5.00 sec")
    monkeypatch.setattr(dbm, "DB", no_connection)
    resp = client.get("/how-it-works")
    assert resp.status_code == 503 and resp.headers["Retry-After"] == "5" and "very busy" in resp.get_data(as_text=True)


def test_resting_workers_hold_no_connection(app, monkeypatch):
    import threading
    import worker
    opened = []
    real = worker.DB
    monkeypatch.setattr(worker, "DB", lambda *a, **kw: opened.append(kw.get("kind")) or real(*a, **kw))
    pace = worker.Pace(resting=True)
    pace.busy_until = 0                                                 # resting from the start
    stop = threading.Event()
    t = threading.Thread(target=worker.worker_thread, args=(1, stop, 0.01, False, pace))
    t.start()
    stop.wait(0.2)
    stop.set()
    t.join(2)
    assert opened == []                                                 # worker 1 never touched the database while resting


# ---------------------------------------------------------------- uploads, sessions, rate limits (BUG-022, 015, 020)
def test_an_upload_must_be_what_its_name_says():
    from arbiter.teams import looks_like
    assert looks_like(".pdf", b"%PDF-1.4 deck") and looks_like(".png", b"\x89PNG\r\n\x1a\n...") and looks_like(".txt", "नमस्ते".encode())
    assert not looks_like(".pdf", b"MZ\x90\x00 a program") and not looks_like(".png", b"<svg onload=alert(1)>")
    assert not looks_like(".txt", b"MZ\x00\x00") and looks_like(".pptx", b"PK\x03\x04...") and not looks_like(".jpg", b"GIF89a")


def test_signing_out_ends_every_copy_of_the_session(app):
    from tests.conftest import sign_in
    phone, laptop = app.test_client(), app.test_client()
    token = sign_in(phone, "ananya@college.edu", "Ananya")
    with phone.session_transaction() as s:
        stolen = dict(s)                                                  # a copy of the cookie, as a thief would have
    with laptop.session_transaction() as s:
        s.update(stolen)
    assert laptop.get("/home").status_code == 302 and "/login" not in laptop.get("/home").headers["Location"]
    phone.post("/logout", data={"csrf": token})
    assert "/login" in laptop.get("/home").headers["Location"]           # the copy no longer works


def test_rate_limits_are_counted_in_the_database(app):
    """Two web processes share one count: here, two clients that are the same person count together."""
    from arbiter import limits
    from arbiter.db import DB
    from flask import g
    limit, _window = limits.LIMITS["dev_login"]
    with app.test_request_context("/dev-login", method="POST"):
        g.db, g.user = DB(), {"id": "u-same"}                           # the app's teardown commits and closes it
        results = [limits.too_many("dev_login") for _ in range(limit + 1)]
        assert results[:limit] == [False] * limit and results[-1] is True
        assert g.db.value("SELECT n FROM rate_hits WHERE key = ?", ("dev_login|u:u-same",)) == limit + 1


# ---------------------------------------------------------------- CSP nonces (BUG-018)
def test_only_scripts_this_page_wrote_can_run(client):
    import re
    pages = [client.get(p) for p in ("/", "/pricing", "/how-it-works", "/login")]
    nonces = set()
    for r in pages:
        csp = r.headers["Content-Security-Policy"]
        script_src = re.search(r"script-src ([^;]*)", csp).group(1)
        assert "'unsafe-inline'" not in script_src
        nonce = re.search(r"'nonce-([^']+)'", script_src).group(1)
        nonces.add(nonce)
        html = r.get_data(as_text=True)
        for tag in re.findall(r"<script\b[^>]*>", html):
            assert "src=" in tag or 'type="application/json"' in tag or f'nonce="{nonce}"' in tag, tag
        assert not re.search(r'\son(click|submit|change|load|error)="', html)
    assert len(nonces) == len(pages)                                   # a fresh nonce for every response


# ---------------------------------------------------------------- the organizer's live-day controls (BUG-016)
def test_organizer_can_withdraw_a_team_remove_a_member_and_extend_a_deadline(app):
    import json
    from arbiter import people, teams as tm
    from arbiter.db import DB
    from tests.test_engine import live_event, one
    c, token, org, slug = live_event(app, n_teams=2)
    ev = one("SELECT * FROM events WHERE slug = ?", (slug,))
    team = one("SELECT * FROM teams WHERE event_id = ? AND name = 'Team 0'", (ev["id"],))
    base = f"/org/{org['slug']}/e/{slug}"

    d = DB()                                                            # a second person joins Team 0
    mate = people.sign_in(d, "mate@college.edu", "Mate")
    tm.join_team(d, ev, mate, team["invite_code"])
    d.commit()
    d.close()
    lead = one("SELECT user_id FROM team_members WHERE team_id = ? AND role = 'lead'", (team["id"],))["user_id"]

    page = c.get(f"{base}/t/{team['slug']}").get_data(as_text=True)
    assert "Manage this team" in page and 'data-confirm="Withdraw' in page
    c.post(f"{base}/t/{team['slug']}/manage", data={"csrf": token, "do": "remove_member", "user_id": lead})
    assert one("SELECT COUNT(*) AS n FROM team_members WHERE team_id = ?", (team["id"],))["n"] == 1
    assert one("SELECT role FROM team_members WHERE team_id = ?", (team["id"],))["role"] == "lead"     # the mate leads now

    c.post(f"{base}/t/{team['slug']}/manage", data={"csrf": token, "do": "withdraw"})
    assert one("SELECT status FROM teams WHERE id = ?", (team["id"],))["status"] == "withdrawn"
    assert "Withdrawn" in c.get(f"{base}/teams").get_data(as_text=True)
    c.post(f"{base}/t/{team['slug']}/manage", data={"csrf": token, "do": "restore"})
    assert one("SELECT status FROM teams WHERE id = ?", (team["id"],))["status"] == "active"

    phase = one("SELECT * FROM phases WHERE event_id = ? AND deadline != '' ORDER BY deadline DESC", (ev["id"],))
    assert "Give the teams more time" in c.get(f"{base}/teams").get_data(as_text=True)
    later = phase["deadline"][:11] + "23:30"
    c.post(f"{base}/deadline", data={"csrf": token, "phase_id": phase["id"], "deadline": later, "announce": "1"})
    assert one("SELECT deadline FROM phases WHERE id = ?", (phase["id"],))["deadline"] == later
    assert one("SELECT ends_at FROM events WHERE id = ?", (ev["id"],))["ends_at"] == later              # the last round: the end moves
    assert one("SELECT title FROM announcements WHERE event_id = ?", (ev["id"],))["title"].startswith("More time")
    c.post(f"{base}/deadline", data={"csrf": token, "phase_id": phase["id"], "deadline": phase["deadline"]})   # earlier: refused
    assert one("SELECT deadline FROM phases WHERE id = ?", (phase["id"],))["deadline"] == later
    from tests.test_engine import all_
    actions = {r["action"] for r in all_("SELECT action FROM audit_log WHERE event_id = ?", (ev["id"],))}
    assert {"member_removed", "team_withdrawn", "team_restored", "deadline_extended"} <= actions


def test_a_judge_who_scored_no_team_never_breaks_the_scores():
    """Found in the browser check (11 Dec): after the results, a judge with no scores made normalise() raise KeyError, so
    the organizer's teams page, results and CSV gave a 500."""
    from arbiter.ranking import normalise
    assert normalise({"a@j.org": {"t1": 80, "t2": 60}, "b@j.org": {}}) == {"t1": 80, "t2": 60}
