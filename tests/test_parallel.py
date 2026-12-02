"""Parallel jobs: many workers never take the same job, the next stage starts exactly once, and the GitHub calls per team stay
far inside the 5,000-an-hour limit for 200 teams."""
import json
import os
import threading
import time

import pytest

import worker
from arbiter import ai, engine, github
from arbiter.db import DB, new_id, now
from tests.fake_http import FakeGitHubHTTP, SlowModels
from tests.test_engine import live_event, one, all_

sqlite_only = pytest.mark.skipif(bool(os.getenv("ARBITER_TEST_DATABASE_URL")), reason="checks SQLite itself")


def wait_until(check, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_many_workers_never_run_the_same_job_twice(app, monkeypatch):
    ran, lock = [], threading.Lock()

    def slow_noop(db, job):
        time.sleep(0.002)
        with lock:
            ran.append(job["id"])
    monkeypatch.setitem(engine.HANDLERS, "noop", slow_noop)
    d = DB()
    for i in range(300):
        engine.enqueue(d, "noop", "", "", {"i": i})
    d.commit()
    d.close()
    stop, threads = worker.start_pool(8, idle=0.02, ticks=False)
    try:
        assert wait_until(lambda: len(ran) >= 300, 60)
        time.sleep(0.2)
    finally:
        stop.set()
        for t in threads:
            t.join(5)
    assert len(ran) == 300 and len(set(ran)) == 300                           # each job exactly once
    assert one("SELECT COUNT(*) AS n FROM jobs WHERE status = 'done' AND attempts = 1")["n"] == 300
    assert one("SELECT COUNT(*) AS n FROM jobs WHERE started_at = ''")["n"] == 0


def test_a_stuck_job_goes_back_in_the_queue_after_its_lease(app):
    d = DB()
    engine.enqueue(d, "noop", "", "")
    d.run("UPDATE jobs SET status = 'running', lease_until = '2000-01-01T00:00:00'")
    assert engine.recover_stuck(d) == 1 and d.one("SELECT status FROM jobs")["status"] == "queued"
    d.close()


def test_the_whole_pipeline_in_parallel_starts_each_stage_exactly_once(app, monkeypatch):
    fake = FakeGitHubHTTP().install(monkeypatch)
    monkeypatch.setattr(ai, "TRANSPORT", SlowModels({"review": 0.05, "deep": 0.05}))
    monkeypatch.setattr(engine, "BUILD_POLL_S", 0)
    c, token, org, slug = live_event(app, n_teams=5)
    c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token, "confirm": "yes"})
    stop, threads = worker.start_pool(6, idle=0.02, ticks=False)
    try:
        assert wait_until(lambda: "reports_ready" in (one("SELECT settings FROM events WHERE slug = ?", (slug,))["settings"]), 90)
    finally:
        stop.set()
        for t in threads:
            t.join(5)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))
    assert one("SELECT COUNT(*) AS n FROM jobs WHERE kind = 'rank' AND event_id = ?", (e["id"],))["n"] == 1
    assert one("SELECT COUNT(*) AS n FROM jobs WHERE kind = 'finish' AND event_id = ?", (e["id"],))["n"] == 1
    assert one("SELECT COUNT(*) AS n FROM ranking WHERE event_id = ?", (e["id"],))["n"] == 5
    assert one("SELECT COUNT(*) AS n FROM jobs WHERE status = 'failed'")["n"] == 0
    assert sorted(fake.teams_sent) == sorted(set(fake.teams_sent)) and len(fake.teams_sent) == 5   # every team once, never twice
    assert len(fake.dispatched) <= 5                                                      # in fewer GitHub runs


def test_github_calls_per_team_stay_inside_the_hourly_limit_for_200_teams(app, monkeypatch, tmp_path):
    fake = FakeGitHubHTTP().install(monkeypatch)
    monkeypatch.setattr(ai, "TRANSPORT", SlowModels())
    monkeypatch.setattr(engine, "BUILD_POLL_S", 0)
    c, token, org, slug = live_event(app, n_teams=4)
    c.post(f"/org/{org['slug']}/e/{slug}/start-judging", data={"csrf": token, "confirm": "yes"})
    d = DB()
    for _ in range(80):
        if not engine.run_due(d):
            github._runs_cache["at"] = 0                                         # the shared runs list is refreshed by time
            time.sleep(0.01)
        if "reports_ready" in d.one("SELECT settings FROM events WHERE slug = ?", (slug,))["settings"]:
            break
    d.close()
    assert "reports_ready" in one("SELECT settings FROM events WHERE slug = ?", (slug,))["settings"]
    team_calls = [p for m, p in fake.calls if "/repos/t" in p]                   # calls about teams' own repositories
    per_team = len(team_calls) / 4
    tarballs = [p for p in team_calls if "/tarball/" in p]
    assert len(tarballs) == 4                                                   # downloaded once, reused by the review and deep review
    runner_calls = len(fake.calls) - len(team_calls)
    assert per_team <= 13, per_team                                             # was ~34 before 23 Nov
    # 200 teams: team calls plus the runner's (dispatch, artifact, download per team, plus the shared runs list every 15 s for 40 min)
    total_for_200 = 200 * per_team + 200 * 3 + (40 * 60 / github.RUNS_FRESH_S) * 2
    assert total_for_200 < 5000 * 0.8, total_for_200                            # with a fifth spare for watching and retries
    assert not list((tmp_path / "uploads" / "_code").glob("*.tgz"))               # code downloads are deleted at the finish


def test_the_runs_list_is_shared_between_teams(app, monkeypatch):
    fake = FakeGitHubHTTP().install(monkeypatch)
    for i in range(30):
        github.find_check(f"run-{i}")
    assert sum(1 for m, p in fake.calls if p.endswith("/runs")) == 1


@sqlite_only
def test_a_model_call_never_holds_the_database(app, monkeypatch):
    """While one worker waits for a model, another worker can still write."""
    c, token, org, slug = live_event(app, n_teams=1)
    started, release = threading.Event(), threading.Event()

    def slow(model, messages, max_tokens, json_mode):
        started.set()
        release.wait(10)
        return {"text": "{}", "finish": "stop", "tokens_in": 1, "tokens_out": 1, "cached": 0, "cost_usd": 0}
    monkeypatch.setattr(ai, "TRANSPORT", slow)
    e = one("SELECT * FROM events WHERE slug = ?", (slug,))

    def call():
        d = DB()
        ai.call(d, event=e, team_id="", step="review", role="review", system="s", user="u")
        d.commit()
        d.close()
    t = threading.Thread(target=call)
    t.start()
    assert started.wait(10)
    other = DB()
    other.conn.execute("PRAGMA busy_timeout = 1000")
    t0 = time.time()
    other.run("UPDATE events SET tagline = 'written meanwhile' WHERE id = ?", (e["id"],))
    other.commit()
    assert time.time() - t0 < 1.0
    other.close()
    release.set()
    t.join(10)
