"""Can Arbiter judge 200 teams within an hour? A demo run on this laptop, free: the real engine, the real worker pool and a real
SQLite database, with a fake GitHub and fake models that WAIT as long as the real ones did in the 23 Nov live test (GitHub
checks 90 s with at most 20 at once, Haiku 13 s, DeepSeek 35 s, Sonnet ranking 35 s, Sonnet deep review 75 s, GitHub calls
0.3-3 s). Every wait is divided by --scale, so a 60x run of a 30-minute judging takes 30 seconds; the time is reported both ways.

    .venv/Scripts/python scale_demo.py                      # 200 teams, 10 workers, top 25 deep-reviewed, 60x faster
    .venv/Scripts/python scale_demo.py --serve 8802         # also serve the live progress board while it runs

Nothing is sent anywhere: no AI key is used and no GitHub call leaves the laptop."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# measured on 23 Nov (seconds); scaled below
GITHUB_WAITS = {"info": 0.4, "commits": 0.6, "stats": 0.3, "tarball": 3.0, "dispatch": 0.6, "list": 0.8, "artifact": 1.5}
MODEL_WAITS = {"vision": 13, "review": 35, "rank": 35, "deep": 75}
CHECK_SECONDS = 90


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)          # results show as they come, on any console
    ap = argparse.ArgumentParser()
    ap.add_argument("--teams", type=int, default=200)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--deep", type=int, default=25)
    ap.add_argument("--scale", type=float, default=60.0)
    ap.add_argument("--serve", type=int, default=0, help="also serve the progress board on this port")
    ap.add_argument("--db", default=str(Path(tempfile.gettempdir()) / "arbiter-scale-demo.db"))
    a = ap.parse_args()

    for suffix in ("", "-wal", "-shm"):
        Path(a.db + suffix).unlink(missing_ok=True)
    uploads = Path(tempfile.mkdtemp(prefix="arbiter-scale-uploads-"))
    os.environ.update({"ARBITER_DB_PATH": a.db, "ARBITER_UPLOADS": str(uploads), "ARBITER_DEV_LOGIN": "1",
                       "ARBITER_WORKERS": str(a.workers), "FOUNDER_EMAILS": "founder@scale-demo.test"})
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ.pop("DATABASE_URL", None)

    import worker
    from arbiter import ai, create_app, engine, github, progress
    from arbiter.db import DB, init_db, new_id, now, short_code
    from tests.fake_http import FakeGitHubHTTP, SlowModels
    from tests.test_setup import approved_org, new_event

    init_db()
    app = create_app({"TESTING": True})
    c, token, org = approved_org(app, email="organizer@scale-demo.test", name="Scale Demo Club")
    slug, base = new_event(c, token, org, name="Scale Demo Hackathon")
    c.post(f"{base}/format", data={"csrf": token, "starts_at": "2026-11-22T09:00", "ends_at": "2026-11-23T09:00",
                                   "teams_min": str(a.teams), "teams_max": str(a.teams), "kinds": ["web"]})
    d = DB()
    e = d.one("SELECT * FROM events WHERE slug = ?", (slug,))
    d.run("UPDATE events SET status = 'live', max_deep_reviews = ?, ai_budget_paise = 0 WHERE id = ?", (a.deep, e["id"]))
    for i in range(a.teams):
        d.insert("teams", {"id": new_id(), "event_id": e["id"], "name": f"Team {i:03d}", "slug": f"team-{i:03d}",
                           "project_name": f"P{i:03d}", "repo_url": f"https://github.com/team{i}/project{i}", "live_url": "https://x.app",
                           "invite_code": short_code(10), "created_by": "demo", "created_at": now()})
    d.commit()
    e = d.one("SELECT * FROM events WHERE id = ?", (e["id"],))

    s = a.scale
    FakeGitHubHTTP({k: v / s for k, v in GITHUB_WAITS.items()}, check_s=CHECK_SECONDS / s, at_once=20,
                   dates=("2026-11-23T02:00:00Z", "2026-11-22T12:00:00Z", "2026-11-22T04:00:00Z")).install()
    ai.TRANSPORT = SlowModels({k: v / s for k, v in MODEL_WAITS.items()})
    engine.BUILD_POLL_S = max(1, round(60 / s))
    github.RUNS_FRESH_S = 15 / s

    if a.serve:
        threading.Thread(target=lambda: app.run(host="127.0.0.1", port=a.serve, threaded=True, use_reloader=False),
                         daemon=True).start()
        print(f"Progress board: http://127.0.0.1:{a.serve}/login  (test sign-in as organizer@scale-demo.test), then /progress/{slug}")
        time.sleep(float(os.getenv("SCALE_DEMO_WAIT", "0")))

    print(f"{a.teams} teams, {a.workers} jobs at once, top {a.deep} deep-reviewed; every wait divided by {s:g}.")
    engine.start_judging(d, e)
    d.commit()
    t0 = time.time()
    stop, threads = worker.start_pool(a.workers, idle=min(2.0, 30 / s), ticks=False)
    last = 0.0
    while True:
        time.sleep(0.5)
        e = d.one("SELECT * FROM events WHERE id = ?", (e["id"],))
        if "reports_ready" in e["settings"]:
            break
        if time.time() - last >= 5:
            last = time.time()
            b = progress.board(d, e)
            print(f"  {(time.time() - t0) * s / 60:5.1f} min (simulated): {b['percent']:3d}% · done {b['counts']['done']} · "
                  f"working {b['counts']['active']} · failed {b['counts']['failed']}")
        if time.time() - t0 > 3600:
            print("Stopped after an hour of real time.")
            break
    real = time.time() - t0
    stop.set()
    for t in threads:
        t.join(10)
    failed = d.value("SELECT COUNT(*) AS n FROM jobs WHERE status = 'failed'", default=0)
    reports = d.value("SELECT COUNT(*) AS n FROM reports r JOIN teams t ON t.id = r.team_id WHERE t.event_id = ? AND r.kind = 'base'", (e["id"],), 0)
    deep = d.value("SELECT COUNT(*) AS n FROM reports r JOIN teams t ON t.id = r.team_id WHERE t.event_id = ? AND r.kind = 'deep'", (e["id"],), 0)
    ranked = d.value("SELECT COUNT(*) AS n FROM ranking WHERE event_id = ?", (e["id"],), 0)
    jobs = d.value("SELECT COUNT(*) AS n FROM jobs WHERE event_id = ?", (e["id"],), 0)
    gh = sum(github.CALLS.values())
    print()
    print(f"Finished: {reports} reports, {ranked} teams ranked, {deep} deep reviews, {jobs} jobs, {failed} failed.")
    print(f"Time: {real:.0f} s on this laptop = {real * s / 60:.0f} minutes at real speed (target: under 60).")
    print(f"GitHub API calls: {gh} (limit 5,000 an hour).")
    d.close()
    if not a.serve:
        shutil.rmtree(uploads, ignore_errors=True)
    else:
        print("The board stays up; press Ctrl+C to stop.")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
