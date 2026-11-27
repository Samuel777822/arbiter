"""27 Nov: with nothing to do, the workers stop asking the database every 2 seconds, so Neon's free database can sleep.
A form sent in the same process (or a hackathon starting soon) wakes them."""
import time
from datetime import timedelta

import worker
from arbiter import clock, engine
from arbiter.db import DB
from tests.test_parallel import wait_until


def test_has_work_only_when_jobs_wait_or_a_hackathon_runs_or_starts_soon(app):
    from tests.test_setup import approved_org, new_event
    d = DB()
    assert engine.has_work(d) is False
    c, token, org = approved_org(app)
    slug, base = new_event(c, token, org)
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    for job in d.all("SELECT id FROM jobs"):
        d.run("UPDATE jobs SET status = 'done' WHERE id = ?", (job["id"],))
    soon = (clock.utcnow() + timedelta(minutes=20)).astimezone(clock.tz("Asia/Kolkata")).strftime("%Y-%m-%dT%H:%M")
    later = (clock.utcnow() + timedelta(hours=3)).astimezone(clock.tz("Asia/Kolkata")).strftime("%Y-%m-%dT%H:%M")
    d.run("UPDATE events SET status = 'ready', starts_at = ?, timezone = 'Asia/Kolkata' WHERE id = ?", (later, e["id"]))
    assert engine.has_work(d) is False
    d.run("UPDATE events SET starts_at = ? WHERE id = ?", (soon, e["id"]))
    assert engine.has_work(d) is True
    d.run("UPDATE events SET status = 'judging' WHERE id = ?", (e["id"],))
    assert engine.has_work(d) is False                            # judges scoring for days must not keep it awake
    engine.enqueue(d, "noop", e["id"])
    assert engine.has_work(d) is True
    d.close()


def test_resting_workers_stop_asking_and_a_sent_form_wakes_them(app, monkeypatch):
    monkeypatch.setattr(worker, "BUSY_FOR", 0.3)
    monkeypatch.setenv("ARBITER_REST_MIN", "60")
    ran, asks = [], []
    monkeypatch.setitem(engine.HANDLERS, "noop", lambda db, job: ran.append(job["id"]))
    real_run_one = engine.run_one
    monkeypatch.setattr(engine, "run_one", lambda db: asks.append(1) or real_run_one(db))
    engine.WAKE.clear()
    stop, threads = worker.start_pool(4, idle=0.02, resting=True)
    try:
        time.sleep(0.6)                                           # awake for 0.3 s after starting, then resting
        before = len(asks)
        time.sleep(0.4)
        assert len(asks) == before                                # resting: no database calls at all
        d = DB()
        engine.enqueue(d, "noop", "")
        d.commit()
        d.close()
        time.sleep(0.2)
        assert not ran                                            # nobody asked yet
        engine.WAKE.set()                                         # what a sent form does
        assert wait_until(lambda: len(ran) == 1, 5)
    finally:
        stop.set()
        for t in threads:
            t.join(5)


def test_the_post_teardown_wakes_the_worker(app, client):
    engine.WAKE.clear()
    client.get("/login")
    assert not engine.WAKE.is_set()
    from tests.conftest import sign_in
    sign_in(client, "someone@college.edu")
    assert engine.WAKE.is_set()


def test_the_keep_awake_page_never_opens_the_database(app, client, monkeypatch):
    from arbiter import db as dbmod
    opened = []
    real = dbmod.DB.__init__
    monkeypatch.setattr(dbmod.DB, "__init__", lambda self, conn=None: opened.append(1) or real(self, conn))
    assert client.get("/alive").get_json() == {"ok": True}
    assert client.get("/static/arbiter.css").status_code == 200
    assert not opened
    assert client.get("/healthz").get_json() == {"ok": True} and opened         # the health check does use it


def test_commit_reading_is_capped_however_long_the_event():
    """27 Nov: the AI reads a team's commits at most 48 times, an hour or more apart, so a 7-day event costs no more than 2 days."""
    from datetime import timedelta
    from arbiter import clock, engine
    assert engine.watch_gap_min(24) == 60 and engine.watch_gap_min(168) == 210          # 7 days: every 3.5 hours
    assert engine.watch_read_due({}, 24)                                                # first read: at once
    just = (clock.utcnow() - timedelta(minutes=30)).isoformat(timespec="seconds")
    hour = (clock.utcnow() - timedelta(minutes=61)).isoformat(timespec="seconds")
    assert not engine.watch_read_due({"reads": 3, "read_at": just}, 24)                # 30 minutes later: wait
    assert engine.watch_read_due({"reads": 3, "read_at": hour}, 24)
    assert not engine.watch_read_due({"reads": 48, "read_at": hour}, 24)              # the 48 reads are used up
