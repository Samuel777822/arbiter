import os
import re
from datetime import datetime, timezone

import pytest

from arbiter import create_app
from arbiter.db import DB, init_db

TEST_NOW = datetime(2026, 12, 3, 4, 30, tzinfo=timezone.utc)     # 3 Dec 2026, 10:00 in India: before every fixture's event


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("ARBITER_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("ARBITER_DEV_LOGIN", "1")
    monkeypatch.setenv("FOUNDER_EMAILS", "founder@arbiter.test")
    monkeypatch.setenv("ARBITER_UPLOADS", str(tmp_path / "uploads"))
    from arbiter import clock, engine, limits, linkcheck
    # 11 Dec (audit BUG-021): the fixtures hard-code hackathons on 5-6 Dec 2026, so "now" starts on 3 Dec 2026 (10:00 India)
    # in every test, never the real date. A test that needs another moment moves the clock itself (clock.set_now).
    clock.set_now(TEST_NOW)
    # 1 Dec: in production the organizer presses Start judging; the older end-to-end tests let it start at the deadline
    # (tests/test_start_judging.py covers the organizer's flow with this off)
    monkeypatch.setattr(engine, "AUTO_START_JUDGING", True)
    monkeypatch.setattr(linkcheck, "check_repo", lambda url: {"ok": True, "text": "Found on GitHub, and public."} if url else {})
    monkeypatch.setattr(linkcheck, "check_live", lambda url: {"ok": True, "text": "Your live site opens."} if url else {})
    monkeypatch.setattr(linkcheck, "INLINE", True)       # 11 Dec: the link check runs at commit, in the request's own thread
    limits.reset()                                        # rate limits count per test, not across the whole run
    from arbiter import ai as _ai
    _ai.breaker_reset()                                   # 2 Dec: AI circuit breakers start closed in every test
    monkeypatch.delenv("APP_ENV", raising=False)
    pg = os.getenv("ARBITER_TEST_DATABASE_URL", "")       # run every test on PostgreSQL too (an empty, throwaway database)
    if pg:
        monkeypatch.setenv("DATABASE_URL", pg)
        import psycopg
        with psycopg.connect(pg, autocommit=True) as conn:
            conn.execute("DROP SCHEMA public CASCADE")
            conn.execute("CREATE SCHEMA public")
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    init_db()
    return create_app({"TESTING": True})


@pytest.fixture()
def client(app):
    return app.test_client()


def csrf_of(client, path="/login"):
    page = client.get(path).get_data(as_text=True)
    m = re.search(r'name="csrf" value="([^"]+)"', page)
    assert m, "no csrf field on " + path
    return m.group(1)


def sign_in(client, email, name=""):
    """Sign in with the localhost-only test sign-in. Returns a fresh csrf token for the new session."""
    token = csrf_of(client)
    resp = client.post("/dev-login", data={"csrf": token, "email": email, "name": name, "next": "/home"})
    assert resp.status_code == 302
    return csrf_of(client, "/welcome") if False else _csrf_after(client)


def _csrf_after(client):
    with client.session_transaction() as s:
        return s["csrf"]


@pytest.fixture()
def db(app):
    d = DB()
    yield d
    d.commit()
    d.close()


def without_judges(client, token, base):
    """9 Dec (boss): results are published only once every judge has submitted. For tests about something else (certificates,
    the leaderboard, the gallery), the organizer presses "Continue without" on every judge who hasn't submitted. base is
    /org/<org>/e/<event>."""
    d = DB()
    try:
        emails = [r["email"] for r in d.all("SELECT j.email FROM event_judges j JOIN events e ON e.id = j.event_id "
                                              "WHERE e.slug = ? AND j.submitted_at = '' AND j.skipped_at = ''", (base.rstrip("/").split("/")[-1],))]
    finally:
        d.close()
    for email in emails:
        assert client.post(f"{base}/judge-scores", data={"csrf": token, "email": email, "do": "skip"}).status_code == 302
