"""The engine: a job queue, the clock that moves hackathons along, and every step from the first commit to the judges' room.

  tick():  ready -> live when the event starts · every 30 min while live: 'watch' each team · each deadline: 'freeze' each team
           at its deadline commit · after the last deadline: live -> judging and 'facts' for every team
  facts -> build (GitHub Actions) -> build_poll -> vision (Haiku) -> review (DeepSeek) -> when all reviewed: rank (Sonnet ranks
  every team) -> deep (Sonnet) for the organizer's top N -> finish: reports ready, organizers and judges told.

Fairness: code is judged exactly as it was at the deadline commit; anything later is shown separately. The score is computed
here from the organizer's weights, never made up by a model."""
from __future__ import annotations

import json
import logging
import os
import math
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from . import ai, clock, events as ev, files, github, mail, prompts, runner, snapshot, teams as tm
from .db import DB, new_id, now

log = logging.getLogger("arbiter.engine")

REVIEW_CODE_CHARS = 220_000          # ≈ 55K tokens: fits DeepSeek cheaply and stays under Haiku's 100K fallback limit
DEEP_CODE_CHARS = 420_000            # the most code a deep review may ever see (before the token budget below)
DEEP_PROMPT_TOKENS = 100_000         # 27 Nov: the WHOLE deep-review prompt (rules, facts, first report and code) stays near this.
                                     # GateHub's was 189K tokens and cost ₹53; at 100K a deep review costs about ₹29.
CHARS_PER_TOKEN = 3.0                # careful: code and minified text pack more tokens per character than prose
WATCH_EVERY_MIN = 30                 # GitHub is asked for new commits this often (free)
WATCH_AI_MAX = 48                    # 27 Nov: the AI reads a team's new commits at most this many times per event,
WATCH_AI_GAP_MIN = 60                # and at least an hour apart (longer for long events), so a 7-day event costs no more
                                     # than a 2-day one. Commits in between wait for the next read; nothing is lost.
AUTO_START_JUDGING = False           # 1 Dec (boss): organizers accept late work, so the ORGANIZER presses Start judging;
                                     # at the deadline Arbiter only emails them (older tests switch this on)
JUDGING_GRACE_MIN = 2                # 1 Dec: the freeze already takes each team's last commit before the deadline
RANK_BY_MIN = 18                     # 1 Dec (boss: reports within 30 minutes): this long after judging starts, Arbiter ranks
FINISH_BY_MIN = 25                   # the teams that are ready and finishes after; a team still being checked joins below
AWAKE_MAX_MIN = 120                  # keep the worker awake this long after judging starts, until the reports are ready
AI_KINDS = {"watch", "vision", "review", "rank", "shortlist", "deep", "write"}   # two tries: the call has its own fallback model


# ---------------------------------------------------------------- the queue
def enqueue(db: DB, kind: str, event_id: str, team_id: str = "", payload: dict | None = None, *, dedupe: str = "",
            delay_s: int = 0) -> bool:
    if dedupe and db.one("SELECT 1 AS x FROM jobs WHERE dedupe = ? AND status IN ('queued', 'running', 'done')", (dedupe,)):
        return False
    run_at = (clock.utcnow() + timedelta(seconds=delay_s)).isoformat(timespec="seconds")
    db.insert("jobs", {"id": new_id(), "kind": kind, "event_id": event_id, "team_id": team_id, "payload": json.dumps(payload or {}),
                       "dedupe": dedupe, "status": "queued", "attempts": 0, "run_at": run_at, "lease_until": "", "last_error": "",
                       "created_at": now(), "finished_at": ""})
    return True


LEASE_MIN = 20                       # 1 Dec: longer than the slowest job (the ranking: 2 x 2 calls of at most 4 min)
BUILD_POLL_S = 15                    # how often a GitHub check is asked whether it has finished
BUILD_WAIT_S = 10                    # a build waiting for a free GitHub slot looks again this often
BUILD_RUN_MAX_MIN = 10               # GitHub's own run time we wait for (the workflow's timeout-minutes is 10)
BUILD_QUEUE_MAX_MIN = 10             # time a dispatched check may sit in GitHub's own queue before we give up on it
BUILD_LOCK = threading.Lock()        # "is there a free slot? then send it" by one worker at a time (check-then-act must be atomic)


def teams_per_check() -> int:
    """2 Dec (boss: throughput): how many teams one GitHub run checks side by side. GitHub limits the RUNS at once (18 of
    the account's 20 on Free), not the teams, so 3 per run checks 54 teams at once. A private repository's machine has 2
    cores; 3 installs at once share it well (most of an install is waiting on the network)."""
    try:
        return max(1, min(6, int(os.getenv("ARBITER_TEAMS_PER_CHECK", "3"))))
    except ValueError:
        return 3


def max_builds() -> int:
    """How many GitHub checks Arbiter keeps in flight at once, for the whole account (1 Dec, boss: "the best number").
    GitHub Free runs at most 20 jobs at once across ALL of the account's repositories (Pro 40, Team 60), and queues the rest
    on its side, where a private repository's short-lived download link can expire and our timer would keep running.
    So Arbiter keeps its own queue and sends at most 18 (2 spare for the account's other workflows)."""
    try:
        return max(1, int(os.getenv("ARBITER_MAX_BUILDS", "18")))
    except ValueError:
        return 18
ADVANCE_LOCK = threading.Lock()      # "is everyone done? then start the next stage" is decided by one worker at a time
WAKE = threading.Event()             # set after a form is sent in this process: a resting worker looks for new jobs at once
SOON_MIN = 35                        # a hackathon starting this soon keeps the worker awake


def sweep_outbox(db: DB) -> None:
    """11 Dec (audit BUG-029): emails that failed are tried again when due, and emails whose sender stopped (a deploy) are
    picked up. Sending happens on the mail threads, never on the worker that moves the clock."""
    from . import mail
    try:
        mail.deliver_soon(mail.due(db))
    except Exception:
        log.exception("outbox sweep failed")
        db.rollback()


def has_work(db: DB) -> bool:
    """Is there anything for the worker to do now or soon? When not, it rests and the free database can sleep."""
    from . import mail
    if db.one("SELECT 1 AS x FROM jobs WHERE status IN ('queued', 'running') LIMIT 1"):
        return True
    if mail.pending(db):                                    # 11 Dec: emails still going out or due another try
        return True
    if db.one("SELECT 1 AS x FROM events WHERE status = 'live' LIMIT 1"):    # watching commits every 30 minutes
        return True
    for e in db.all("SELECT settings FROM events WHERE status = 'judging'"):    # the clock below must not sleep through
        mins = judging_minutes(e)
        if mins is not None and mins < AWAKE_MAX_MIN and not json.loads(e["settings"] or "{}").get("reports_ready"):
            return True
    soon = clock.utcnow() + timedelta(minutes=SOON_MIN)
    for e in db.all("SELECT starts_at, timezone FROM events WHERE status = 'ready' AND starts_at != ''"):
        start = clock.to_utc(e["starts_at"], e["timezone"] or "Asia/Kolkata")
        if start and start <= soon:
            return True
    return False


def claim(db: DB) -> dict | None:
    """Take the oldest due job. Safe with many workers: the UPDATE only succeeds while the job is still queued, so two workers
    can never take the same job. Returns the job as it was before taking it (attempts not yet counted)."""
    for _ in range(8):
        stamp = clock.utcnow().isoformat(timespec="seconds")
        job = db.one("SELECT * FROM jobs WHERE status = 'queued' AND run_at <= ? ORDER BY run_at, created_at LIMIT 1", (stamp,))
        if not job:
            db.commit()             # 11 Dec (audit BUG-013): end the read's transaction, never sit "idle in transaction"
            return None
        lease = (clock.utcnow() + timedelta(minutes=LEASE_MIN)).isoformat(timespec="seconds")
        cur = db.run("UPDATE jobs SET status = 'running', attempts = attempts + 1, started_at = ?, lease_until = ? "
                     "WHERE id = ? AND status = 'queued'", (now(), lease, job["id"]))
        db.commit()
        if cur.rowcount == 1:
            return job
    return None                                                     # others keep winning: try again on the next round


def run_one(db: DB) -> bool:
    """Claim and run one job. Each job commits on its own; a failing job retries 3 times; one team's failure never stops
    the others. Returns False when nothing was due."""
    job = claim(db)
    if not job:
        return False
    try:
        HANDLERS[job["kind"]](db, job)
        db.update("jobs", {"id": job["id"]}, {"status": "done", "finished_at": now(), "last_error": ""})
    except Exception as exc:
        db.rollback()
        tries = 2 if job["kind"] in AI_KINDS else 3                        # 1 Dec: short waits, so a retry fits in the 30 minutes
        retry = job["attempts"] + 1 < tries and not isinstance(exc, PermanentError) and not never_retry(exc)
        when = (clock.utcnow() + timedelta(seconds=30 * (job["attempts"] + 1))).isoformat(timespec="seconds")
        message = f"{type(exc).__name__}: {exc}"[:500]
        db.update("jobs", {"id": job["id"]}, {"status": "queued" if retry else "failed", "run_at": when if retry else job["run_at"],
                                              "finished_at": "" if retry else now(),
                                              "last_error": message + "\n" + traceback.format_exc()[-800:]})
        if not retry:
            _after_failure(db, {**job, "last_error": message})
    db.commit()
    if job["event_id"]:
        advance(db, job["event_id"])
    return True


def run_due(db: DB, max_jobs: int = 50) -> int:
    """Run due jobs one after another (tests, and a single worker)."""
    done = 0
    while done < max_jobs and run_one(db):
        done += 1
    return done


def advance(db: DB, event_id: str) -> None:
    """After a job is saved: when every team has its first report, start the ranking; when every deep review is done (or has
    failed for good), finish. Decided after the commit and by one worker at a time, so parallel workers can neither miss
    the moment nor start the same stage twice."""
    with ADVANCE_LOCK:
        if db.one("SELECT 1 AS x FROM teams t WHERE t.event_id = ? AND t.status = 'active'", (event_id,)) and not db.one(
                "SELECT 1 AS x FROM teams t WHERE t.event_id = ? AND t.status = 'active' AND NOT EXISTS "
                "(SELECT 1 FROM reports r WHERE r.team_id = t.id AND r.kind = 'base')", (event_id,)):
            enqueue(db, "rank", event_id, dedupe=f"rank:{event_id}")
        if db.one("SELECT 1 AS x FROM shortlist WHERE event_id = ?", (event_id,)) and not db.one(
                "SELECT 1 AS x FROM shortlist s WHERE s.event_id = ? AND NOT EXISTS (SELECT 1 FROM reports r WHERE r.team_id = s.team_id "
                "AND r.kind = 'deep') AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.team_id = s.team_id AND j.kind = 'deep' "
                "AND j.status = 'failed')", (event_id,)):
            enqueue(db, "finish", event_id, dedupe=f"finish:{event_id}")
        db.commit()


def recover_stuck(db: DB) -> int:
    """A worker that died mid-job leaves it 'running'; once its lease has passed it goes back in the queue."""
    stamp = clock.utcnow().isoformat(timespec="seconds")
    cur = db.run("UPDATE jobs SET status = 'queued', run_at = ? WHERE status = 'running' AND lease_until != '' AND lease_until < ?",
                 (stamp, stamp))
    return cur.rowcount or 0


class PermanentError(RuntimeError):
    """Retrying will not help (e.g. the repository is gone)."""


def never_retry(exc: Exception) -> bool:
    """27 Nov: an empty (409) or missing (404, 410, 451) repository won't change in minutes. Retrying only held every other
    team back (the ranking waits for all reports): fail at once, so the team gets its report and the rest go on."""
    return isinstance(exc, github.GitHubError) and getattr(exc, "status", 0) in (404, 409, 410, 451)


# ---------------------------------------------------------------- the clock
def tick(db: DB) -> None:
    recover_stuck(db)
    sweep_outbox(db)
    for e in db.all("SELECT e.* FROM events e JOIN organizations o ON o.id = e.org_id WHERE o.status = 'approved' "
                    "AND e.status IN ('ready', 'live', 'judging')"):
        tzn = e["timezone"] or "Asia/Kolkata"
        if e["status"] == "ready" and e["starts_at"] and clock.passed(e["starts_at"], tzn):
            db.update("events", {"id": e["id"]}, {"status": "live", "updated_at": now()})
            e["status"] = "live"
        if e["status"] == "judging":
            judging_clock(db, e)
            continue
        if e["status"] != "live":
            continue
        teams = db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active'", (e["id"],))
        slot = int(clock.utcnow().timestamp() // (WATCH_EVERY_MIN * 60))
        for t in teams:
            if t["repo_url"]:
                enqueue(db, "watch", e["id"], t["id"], dedupe=f"watch:{t['id']}:{slot}")
        phases = db.all("SELECT * FROM phases WHERE event_id = ?", (e["id"],))
        for p in phases:
            if p["deadline"] and clock.passed(p["deadline"], tzn):
                for t in teams:
                    enqueue(db, "freeze", e["id"], t["id"], {"phase_id": p["id"]}, dedupe=f"freeze:{p['id']}:{t['id']}")
        last = max([p["deadline"] for p in phases if p["deadline"] and p["judged"]] or [e["ends_at"] or ""])
        if last:
            grace = (datetime.strptime(last[:16], "%Y-%m-%dT%H:%M") + timedelta(minutes=JUDGING_GRACE_MIN)).strftime("%Y-%m-%dT%H:%M")
            if clock.passed(grace, tzn):
                if AUTO_START_JUDGING:
                    start_judging(db, e)
                else:
                    deadline_passed(db, e)
    db.commit()


def judging_minutes(event: dict) -> float | None:
    """Minutes since this event's judging started (None for events from before 1 Dec, which never set the time)."""
    started = json.loads(event.get("settings") or "{}").get("judging_started")
    if not started:
        return None
    return (clock.utcnow() - datetime.fromisoformat(started)).total_seconds() / 60


def judging_clock(db: DB, event: dict) -> None:
    """1 Dec (boss: 200 teams, reports within 30 minutes even in the worst case): the judges never wait for the slowest team.
    RANK_BY_MIN after judging starts, the teams with a first report are ranked even if some are still being checked; those
    join below, by their first-report score, as their reports arrive (ranking.order). FINISH_BY_MIN after, the reports are
    declared ready once the ranking has been made. The dedupe keys are the same as advance()'s, so nothing runs twice."""
    mins = judging_minutes(event)
    if mins is None or json.loads(event.get("settings") or "{}").get("reports_ready"):
        return
    if mins >= RANK_BY_MIN:
        ready = db.one("SELECT COUNT(*) AS n, SUM(CASE WHEN EXISTS (SELECT 1 FROM reports r WHERE r.team_id = t.id AND r.kind = 'base') "
                       "THEN 1 ELSE 0 END) AS ok FROM teams t WHERE t.event_id = ? AND t.status = 'active'", (event["id"],))
        if ready and ready["n"] and (ready["ok"] or 0) * 2 >= ready["n"]:   # never a ranking of almost nobody (e.g. GitHub down)
            enqueue(db, "rank", event["id"], dedupe=f"rank:{event['id']}")
    if mins >= FINISH_BY_MIN and db.one("SELECT 1 AS x FROM jobs WHERE dedupe = ? AND status IN ('done', 'failed')",
                                        (f"rank:{event['id']}",)) and not db.one(
            "SELECT 1 AS x FROM jobs WHERE dedupe = ? AND status IN ('queued', 'running')", (f"rank:{event['id']}",)):
        enqueue(db, "finish", event["id"], dedupe=f"finish:{event['id']}")


def deadline_passed(db: DB, event: dict) -> None:
    """Once, when the last deadline has passed: tell the organizers (who decide when judging starts) and the judges. Arbiter
    keeps watching the teams' commits meanwhile, so the organizer sees who is still pushing."""
    settings = json.loads(event.get("settings") or "{}")
    if settings.get("deadline_mail"):
        return
    settings["deadline_mail"] = clock.utcnow().isoformat(timespec="seconds")
    db.update("events", {"id": event["id"]}, {"settings": json.dumps(settings), "updated_at": now()})
    from . import progress
    s = progress.submissions(db, event)
    org = db.one("SELECT * FROM organizations WHERE id = ?", (event["org_id"],))
    url = f"{mail.base_url()}/org/{org['slug']}/e/{event['slug']}/judging"
    counts = (f"{s['counts']['on_time']} of {s['counts']['all']} teams submitted on time, {s['counts']['late']} changed their code after "
              f"the deadline and {s['counts']['missing']} have not submitted.")
    for m in db.all("SELECT u.email FROM org_members m JOIN users u ON u.id = m.user_id WHERE m.org_id = ?", (org["id"],)):
        mail.send(db, m["email"], f"{event['name']}: the deadline has passed. Start judging when you're ready",
                  f"The deadline for {event['name']} has passed. {counts}\n\nArbiter has not started judging yet: you decide when. "
                  f"Open this page to see every team's status, choose which code to judge, and press Start judging now:\n{url}\n\n"
                  "Once you start, Arbiter reads, tests and ranks every team; the judging room usually opens within about 20 "
                  "minutes, and you and your judges get an email when it does.",
                  kind="deadline_passed", org_id=org["id"], event_id=event["id"])
    for j in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],)):
        mail.send(db, j["email"], f"{event['name']}: the deadline has passed",
                  f"The deadline for {event['name']} has passed. {counts}\n\nThe organizers will start judging shortly. Arbiter then "
                  f"reads, tests and ranks every team, and you will get an email when your judging room opens. You can watch it "
                  f"happen live here: {mail.base_url()}/progress/{event['slug']}",
                  kind="deadline_passed", org_id=org["id"], event_id=event["id"])


def start_judging(db: DB, event: dict, code: str = "deadline") -> None:
    """code: 'deadline' judges each team's last commit before the deadline; 'latest' judges the code as it is now, late
    changes included (the organizer accepted them)."""
    settings = json.loads(event.get("settings") or "{}")
    settings["judging_started"] = clock.utcnow().isoformat(timespec="seconds")     # the same clock judging_clock reads
    settings["judge_code"] = "latest" if code == "latest" else "deadline"
    db.update("events", {"id": event["id"]}, {"status": "judging", "settings": json.dumps(settings), "updated_at": now()})
    db.audit("judging_started", "arbiter", org_id=event["org_id"], event_id=event["id"])
    for t in db.all("SELECT * FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],)):
        enqueue(db, "facts", event["id"], t["id"], dedupe=f"facts:{t['id']}")


# ---------------------------------------------------------------- helpers
def _event(db, job):
    return db.one("SELECT * FROM events WHERE id = ?", (job["event_id"],))


def _team(db, job):
    return db.one("SELECT * FROM teams WHERE id = ?", (job["team_id"],))


def get_facts(db: DB, team_id: str, kind: str) -> dict:
    row = db.one("SELECT data FROM facts WHERE team_id = ? AND kind = ?", (team_id, kind))
    return json.loads(row["data"]) if row else {}


def put_facts(db: DB, team_id: str, kind: str, data: dict) -> None:
    db.run("DELETE FROM facts WHERE team_id = ? AND kind = ?", (team_id, kind))
    db.insert("facts", {"team_id": team_id, "kind": kind, "data": json.dumps(data, ensure_ascii=False)[:400_000], "updated_at": now()})


def final_phase(db: DB, event: dict) -> dict | None:
    phases = db.all("SELECT * FROM phases WHERE event_id = ? AND judged = 1 ORDER BY deadline DESC, position DESC", (event["id"],))
    return phases[0] if phases else None


def frozen_sha(db: DB, event: dict, team: dict) -> str:
    phase = final_phase(db, event)
    if not phase:
        return ""
    row = db.one("SELECT deadline_commit_sha FROM submissions WHERE team_id = ? AND phase_id = ?", (team["id"], phase["id"]))
    return row["deadline_commit_sha"] if row else ""


def _hours(event: dict) -> float:
    return ev.hours_between(event.get("starts_at", ""), event.get("ends_at", ""))


def _repo(team):
    parsed = tm.parse_repo(team.get("repo_url", ""))
    if not parsed:
        raise PermanentError("The team has no valid GitHub repository")
    return parsed


# ---------------------------------------------------------------- watch (during the event)
def job_watch(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    if event["status"] != "live":
        return
    owner, repo = _repo(team)
    notes = get_facts(db, team["id"], "watch")
    new = [c for c in github.commits(owner, repo, since=notes.get("since", ""), max_commits=60) if c["sha"] != notes.get("last_sha")]
    if not new:
        return
    _store_commits(db, event, team, new)
    db.commit()                                                                   # never hold the database during GitHub calls
    if not watch_read_due(notes, _hours(event)):
        return                                    # the commits are saved; the AI reads them together at the next allowed read
    detail = []
    for c in new[:5]:
        try:
            s = github.commit_stats(owner, repo, c["sha"])
            detail.append(f"commit {c['sha'][:7]} {c['date']} @{c['author_login']}: {c['message'][:200]}\n"
                          f"+{s['additions']} -{s['deletions']} in {s['files']} files\n{s['patch'][:6000]}")
        except github.GitHubError:
            detail.append(f"commit {c['sha'][:7]}: {c['message'][:200]}")
    detail += [f"commit {c['sha'][:7]}: {c['message'][:150]}" for c in new[5:30]]
    setup = ev.load(db, event)
    system, user = prompts.watch_prompt(prompts.rulebook(setup, team, _hours(event)), _project_line(team), notes.get("notes", ""),
                                        "\n\n".join(detail)[:40000])
    out = ai.call(db, event=event, team_id=team["id"], step="watch", role="watch", system=system, user=user, max_tokens=900,
                  demo=lambda: {"progress": f"{len(new)} new commit(s).", "features": [], "concerns": [],
                                "notes": (notes.get("notes", "") + f" {len(new)} commits: " + "; ".join(c['message'][:60] for c in new[:5]))[-1200:]})
    d = out["data"]
    log = (notes.get("log") or [])[-40:] + [{"at": now(), "progress": str(d.get("progress", ""))[:300]}]
    put_facts(db, team["id"], "watch", {"notes": str(d.get("notes", ""))[:1500], "last_sha": new[0]["sha"], "since": new[0]["date"],
                                        "features": d.get("features", [])[:20], "concerns": d.get("concerns", [])[:10], "log": log,
                                        "reads": int(notes.get("reads") or 0) + 1, "read_at": clock.utcnow().isoformat(timespec="seconds")})


def watch_gap_min(hours: float) -> float:
    """Minutes between two AI reads of a team's commits: an hour, or longer when the event is long, so the reads are spread
    over the whole event and never exceed WATCH_AI_MAX."""
    return max(WATCH_AI_GAP_MIN, hours * 60 / WATCH_AI_MAX)


def watch_read_due(notes: dict, hours: float) -> bool:
    if int(notes.get("reads") or 0) >= WATCH_AI_MAX:
        return False
    last = _parse_dt(notes.get("read_at") or "")
    return not last or clock.utcnow() - last >= timedelta(minutes=watch_gap_min(hours))


def _project_line(team):
    return f"{team.get('project_name') or team['name']}: {team.get('tagline') or ''} {team.get('own_idea') or ''}".strip()


def _store_commits(db: DB, event: dict, team: dict, commits: list[dict]) -> None:
    start, end = clock.to_utc(event["starts_at"], event["timezone"]), clock.to_utc(event["ends_at"], event["timezone"])
    for c in commits:
        if db.one("SELECT 1 AS x FROM commits WHERE team_id = ? AND sha = ?", (team["id"], c["sha"])):
            if c.get("additions") or c.get("deletions"):                 # seen earlier without its size (while watching): add it now
                db.run("UPDATE commits SET additions = ?, deletions = ?, files_changed = ? WHERE team_id = ? AND sha = ?",
                       (c.get("additions", 0), c.get("deletions", 0), c.get("files", 0), team["id"], c["sha"]))
            continue
        when = _parse_dt(c["date"])
        db.insert("commits", {"id": new_id(), "team_id": team["id"], "sha": c["sha"], "author_login": c["author_login"],
                              "author_email": c["author_email"], "committed_at": c["date"], "additions": c.get("additions", 0),
                              "deletions": c.get("deletions", 0), "files_changed": c.get("files", 0), "message": c["message"],
                              "before_start": 1 if (start and when and when < start) else 0,
                              "after_deadline": 1 if (end and when and when > end) else 0})


def _parse_dt(text: str):
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


# ---------------------------------------------------------------- freeze (at each deadline)
def job_freeze(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    phase = db.one("SELECT * FROM phases WHERE id = ?", (json.loads(job["payload"])["phase_id"],))
    if not team["repo_url"] or not phase:
        return
    owner, repo = _repo(team)
    found = github.commits(owner, repo, until=clock.utc_iso(phase["deadline"], event["timezone"]), max_commits=1)
    sub = tm.submission(db, team, phase)
    db.update("submissions", {"id": sub["id"]}, {"deadline_commit_sha": found[0]["sha"] if found else ""})


# ---------------------------------------------------------------- facts (after the last deadline)
def job_facts(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    if not team["repo_url"]:
        put_facts(db, team["id"], "repo", {"missing": True})
        enqueue(db, "review", event["id"], team["id"], dedupe=f"review:{team['id']}")
        return
    owner, repo = _repo(team)
    info = github.repo_info(owner, repo)
    settings = json.loads(event.get("settings") or "{}")
    latest = settings.get("judge_code") == "latest"
    sha = "" if latest else frozen_sha(db, event, team)
    if latest:     # the code as it was when the organizer pressed Start: never a push made after it, however late this job runs
        started = datetime.fromisoformat(settings["judging_started"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        found = github.commits(owner, repo, until=started, max_commits=1)
        sha = found[0]["sha"] if found else ""
    if not sha:
        phase = final_phase(db, event)
        found = github.commits(owner, repo, until=clock.utc_iso(phase["deadline"] if phase else event["ends_at"], event["timezone"]), max_commits=1)
        sha = found[0]["sha"] if found else ""
        if phase:
            db.update("submissions", {"id": tm.submission(db, team, phase)["id"]}, {"deadline_commit_sha": sha})
    end = clock.to_utc(event["ends_at"], event["timezone"])
    everything = github.commits(owner, repo, until=((end + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ") if end else ""), max_commits=400)
    for c in everything[:6] + everything[-2:]:                                    # newest and the very first: their sizes
        try:
            c.update({k: v for k, v in github.commit_stats(owner, repo, c["sha"]).items() if k in ("additions", "deletions", "files")})
        except github.GitHubError:
            pass
    _store_commits(db, event, team, everything)
    put_facts(db, team["id"], "commits", commit_facts(db, event, team, info))
    db.commit()                                                                   # never hold the database during a download
    repo_facts = {"sha": sha, "info": info}
    if sha:
        snap = snapshot.read_tarball(github.tarball(owner, repo, sha))
        repo_facts.update(snapshot.facts(snap))
        repo_facts["tree"] = [p for p, _ in snap["tree"]][:400]
    put_facts(db, team["id"], "repo", repo_facts)
    enqueue(db, "build", event["id"], team["id"], dedupe=f"build:{team['id']}")


def commit_facts(db: DB, event: dict, team: dict, info: dict) -> dict:
    rows = db.all("SELECT * FROM commits WHERE team_id = ? ORDER BY committed_at", (team["id"],))
    members = tm.members(db, team["id"])
    logins = {m["github_username"].lower(): (m.get("name") or m["github_username"]) for m in members if m.get("github_username")}
    by_author: dict[str, int] = {}
    for r in rows:
        if r["after_deadline"]:
            continue
        who = logins.get((r["author_login"] or "").lower(), r["author_login"] or r["author_email"] or "unknown")
        by_author[who] = by_author.get(who, 0) + max(1, r["additions"] + r["deletions"])
    total = sum(by_author.values()) or 1
    start = clock.to_utc(event["starts_at"], event["timezone"])
    hours = sorted({int((_parse_dt(r["committed_at"]) - start).total_seconds() // 3600) for r in rows
                    if start and _parse_dt(r["committed_at"]) and not r["before_start"] and not r["after_deadline"]})
    largest = max(rows, key=lambda r: r["additions"], default=None)
    created = _parse_dt(info.get("created_at", ""))
    return {"total": len(rows), "before_start": sum(r["before_start"] for r in rows),
            "after_deadline": sum(r["after_deadline"] for r in rows),
            "lines_before_start": sum(r["additions"] for r in rows if r["before_start"]),
            "repo_created_before_start": bool(start and created and created < start),
            "fork_of": info.get("parent", ""),
            "first_commit": {"at": rows[0]["committed_at"], "lines": rows[0]["additions"], "message": rows[0]["message"][:120]} if rows else None,
            "largest_commit": {"at": largest["committed_at"], "lines": largest["additions"], "message": largest["message"][:120]} if largest else None,
            "contributors": [{"who": who, "share": round(100 * n / total)} for who, n in sorted(by_author.items(), key=lambda x: -x[1])][:8],
            "unknown_authors": [w for w in by_author if w not in logins.values()][:5],
            "hours_active": len(hours),
            "per_hour": _per_hour(rows, start, _hours(event))}


def _per_hour(rows, start, hours):
    buckets = [0] * max(1, min(96, math.ceil(hours)))
    for r in rows:
        d = _parse_dt(r["committed_at"])
        if start and d and not r["before_start"] and not r["after_deadline"]:
            i = int((d - start).total_seconds() // 3600)
            if 0 <= i < len(buckets):
                buckets[i] += 1
    return buckets


# ---------------------------------------------------------------- build + screenshots on GitHub Actions
def builds_in_flight(db: DB) -> int:
    """GitHub RUNS sent and not finished yet, across every event. Each team waiting on a run has one build_poll job; teams
    that share a run share its run_id, so this counts runs (what GitHub limits), not teams."""
    runs = set()
    for r in db.all("SELECT payload FROM jobs WHERE kind = 'build_poll' AND status IN ('queued', 'running')"):
        try:
            runs.add(json.loads(r["payload"] or "{}").get("run_id") or r["payload"])
        except ValueError:
            runs.add(r["payload"])
    return len(runs)


def job_build(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    sha = get_facts(db, team["id"], "repo").get("sha", "")
    if not github.runner_repo() or not sha:
        put_facts(db, team["id"], "build", {"ran": False, "why": "The test runner is not set up yet." if sha else "No code to build."})
        enqueue(db, "review", event["id"], team["id"], dedupe=f"review:{team['id']}")
        return
    with BUILD_LOCK:
        if builds_in_flight(db) >= max_builds():                      # every GitHub slot is busy: wait in OUR queue, not GitHub's
            enqueue(db, "build", event["id"], team["id"], delay_s=BUILD_WAIT_S)
            return
        # 2 Dec (throughput): this run also takes other teams that are waiting for a slot, up to teams_per_check() in all.
        # Each is claimed only if still queued (one atomic UPDATE), so no two workers can ever send the same team twice.
        batch, claimed = [(event, team, sha)], []
        for other in db.all("SELECT * FROM jobs WHERE kind = 'build' AND status = 'queued' AND id != ? ORDER BY run_at, created_at "
                            "LIMIT 40", (job["id"],)):
            if len(batch) >= teams_per_check():
                break
            o_team = db.one("SELECT * FROM teams WHERE id = ?", (other["team_id"],))
            o_sha = get_facts(db, other["team_id"], "repo").get("sha", "") if o_team else ""
            if not o_sha or any(b[1]["id"] == other["team_id"] for b in batch):
                continue                                                # left alone: its own job handles it as usual
            took = db.run("UPDATE jobs SET status = 'done', finished_at = ?, last_error = '' WHERE id = ? AND status = 'queued'",
                          (now(), other["id"]))
            if (took.rowcount or 0) == 1:
                claimed.append(other["id"])
                batch.append((db.one("SELECT * FROM events WHERE id = ?", (other["event_id"],)), o_team, o_sha))
        run_id = f"b{new_id()[:12]}"
        teams, polls = [], []
        for ev_row, t, t_sha in batch:
            key = f"{t['id'][:8]}-{t_sha[:7]}"
            code_url = ""
            if (get_facts(db, t["id"], "repo").get("info") or {}).get("private"):
                owner, repo = _repo(t)
                code_url = github.code_download_url(owner, repo, t_sha)    # expires in minutes; no token is stored on the runner
            teams.append({"id": key, "repo": t["repo_url"], "sha": t_sha, "live": t["live_url"] or "", "code": code_url})
            polls.append((ev_row, t, {"run_id": run_id, "team": key, "tries": 0, "queued": 0, "private": bool(code_url)}))
        try:
            github.dispatch_check(run_id=run_id, teams=teams)
        except Exception:
            for jid in claimed:                                         # nothing was sent: the claimed teams wait again
                db.run("UPDATE jobs SET status = 'queued', finished_at = '' WHERE id = ?", (jid,))
            db.commit()
            raise
        for ev_row, t, payload in polls:
            enqueue(db, "build_poll", ev_row["id"], t["id"], payload, delay_s=BUILD_POLL_S)
        db.commit()                                                     # the slot counts at once for the other workers


def job_build_poll(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    payload = json.loads(job["payload"])
    run = github.find_check(payload["run_id"])
    if not run or run["status"] != "completed":
        # only GitHub's own run time counts towards the 25 minutes; time in GitHub's queue has its own, longer limit
        waiting = not run or run["status"] in ("queued", "waiting", "pending", "requested")
        tries, queued = payload.get("tries", 0) + (0 if waiting else 1), payload.get("queued", 0) + (1 if waiting else 0)
        per_min = max(1, 60 // max(1, BUILD_POLL_S))
        if tries >= BUILD_RUN_MAX_MIN * per_min or queued >= BUILD_QUEUE_MAX_MIN * per_min:
            put_facts(db, team["id"], "build", {"ran": False, "why": "GitHub did not finish the check in time." if tries else
                                                "GitHub did not start the check in time."})
            enqueue(db, "review", event["id"], team["id"], dedupe=f"review:{team['id']}")
            return
        enqueue(db, "build_poll", event["id"], team["id"], {**payload, "tries": tries, "queued": queued}, delay_s=BUILD_POLL_S)
        return
    art = runner.read_artifact(github.check_artifact(run["id"]) or b"", team=payload.get("team", ""))
    if payload.get("private"):
        github.delete_check_logs(run["id"])
    put_facts(db, team["id"], "build", runner.summarize_build(art["results"]) if art["results"] else
              {"ran": False, "why": "The check ran but produced no results."})
    browser = dict(art["browser"])
    for view, png in art["screens"].items():
        data, mime = files.shrink_screenshot(png)
        key = f"{event['id']}/{team['id']}/screen-{view}.{'jpg' if mime == 'image/jpeg' else 'png'}"
        files.put(db, key, data, mime)
        browser.setdefault("screens", {})[view] = key
    put_facts(db, team["id"], "browser", browser)
    if browser.get("screens"):
        enqueue(db, "vision", event["id"], team["id"], dedupe=f"vision:{team['id']}")
    else:
        enqueue(db, "review", event["id"], team["id"], dedupe=f"review:{team['id']}")


# ---------------------------------------------------------------- Haiku looks at the live site
def job_vision(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    browser = get_facts(db, team["id"], "browser")
    parts = []
    for view in ("desktop", "mobile"):
        key = (browser.get("screens") or {}).get(view)
        png = files.get(db, key)
        if png:
            parts.append({"type": "text", "text": f"{view} screenshot:"})
            parts.append(ai.image_part(png))
    if parts:
        system, text = prompts.vision_prompt(prompts.rulebook(ev.load(db, event), team, _hours(event)), _project_line(team), browser)
        out = ai.call(db, event=event, team_id=team["id"], step="vision", role="vision", system=system,
                      user=[{"type": "text", "text": text}] + parts, max_tokens=1500,
                      demo=lambda: {"loads": browser.get("ok", True), "first_impression": "The site opens.", "looks_finished": "partly",
                                    "what_is_visible": (browser.get("text") or "")[:200], "matches_project": "unclear", "problems": [],
                                    "mobile_ok": "partly", "notes_for_judges": "Demo mode: screenshots not read by a model."})
        browser["seen"] = out["data"]
        put_facts(db, team["id"], "browser", browser)
    enqueue(db, "review", event["id"], team["id"], dedupe=f"review:{team['id']}")


# ---------------------------------------------------------------- the report on every team
def _answers(db: DB, event: dict, team: dict) -> list[tuple[dict, str]]:
    out = []
    for phase in db.all("SELECT * FROM phases WHERE event_id = ? ORDER BY position", (event["id"],)):
        sub = db.one("SELECT * FROM submissions WHERE team_id = ? AND phase_id = ?", (team["id"], phase["id"]))
        if not sub:
            continue
        values = tm.answers(db, sub["id"])
        for f in db.all("SELECT * FROM form_fields WHERE phase_id = ? ORDER BY position", (phase["id"],)):
            if values.get(f["id"]):
                out.append((f, values[f["id"]]))
    return out


def _inputs(db: DB, event: dict, team: dict):
    setup = ev.load(db, event)
    repo = get_facts(db, team["id"], "repo")
    rb = prompts.rulebook(setup, team, _hours(event))
    tb = prompts.team_block(team, tm.members(db, team["id"]), _answers(db, event, team), repo.get("readme", ""))
    browser = {k: v for k, v in get_facts(db, team["id"], "browser").items() if k not in ("text",)}
    fb = prompts.facts_block(repo, get_facts(db, team["id"], "commits"), get_facts(db, team["id"], "build"), browser,
                             get_facts(db, team["id"], "watch"))
    if json.loads(event.get("settings") or "{}").get("judge_code") == "latest":
        fb += ("\nThe organizers chose to judge every team's LATEST code, including changes made after the deadline. Commits after "
               "the deadline were allowed for every team: do not count them as breaking the rules.")
    return setup, repo, rb, tb, fb


def _code(team: dict, repo: dict, budget: int, names: bool = False):
    if not repo.get("sha"):
        return ([], 0, []) if names else ([], 0)
    owner, name = _repo(team)
    snap = snapshot.read_tarball(github.tarball(owner, name, repo["sha"]))
    files = snapshot.pick_files(snap, budget)
    omitted = max(0, len(snap["files"]) - len(files))
    return (files, omitted, snapshot.omitted_names(snap, files)) if names else (files, omitted)


def deep_code_budget(other_chars: int) -> int:
    """Characters of code that still fit once the rest of the deep-review prompt is counted (never below 60K, so even a
    long first report leaves Sonnet the most important files)."""
    return max(60_000, min(DEEP_CODE_CHARS, int(DEEP_PROMPT_TOKENS * CHARS_PER_TOKEN) - other_chars))


def job_review(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    setup, repo, rb, tb, fb = _inputs(db, event, team)
    if repo.get("missing"):
        body = empty_report("This team did not give a GitHub repository, so nothing could be checked.", "missing_repo")
        save_report(db, event, setup, team, "base", body, "none")
    else:
        files, omitted = _code(team, repo, REVIEW_CODE_CHARS)
        system, user = prompts.review_prompt(rb, tb, fb, files, omitted)
        out = ai.call(db, event=event, team_id=team["id"], step="review", role="review", system=system, user=user, max_tokens=12000,
                      demo=lambda: demo_report(db, setup, team))
        save_report(db, event, setup, team, "base", out["data"], out["model"])
    late_join(db, event, team)                                                 # 1 Dec: checked after the clock ranked
    if json.loads(event.get("settings") or "{}").get("reports_ready"):         # 1 Dec: a team checked after the clock finished
        enqueue(db, "write", event["id"], team["id"], dedupe=f"write:{team['id']}")


def late_join(db: DB, event: dict, team: dict) -> None:
    """1 Dec (boss: "they did everything right and still didn't get a deep review"): when the judging clock ranked before this
    team's first report arrived, the team now gets the place its first-report score earns among the ranked teams, and, if that
    place is inside the deep-review group, the same deep review as every team there. Nothing happens before the ranking."""
    if db.one("SELECT 1 AS x FROM ranking WHERE event_id = ? AND team_id = ?", (event["id"], team["id"])):
        return
    if not db.one("SELECT 1 AS x FROM jobs WHERE dedupe = ? AND status = 'done'", (f"rank:{event['id']}",)):
        return                                                                  # the ranking will include this team itself
    base = db.one("SELECT score FROM reports WHERE team_id = ? AND kind = 'base' ORDER BY version DESC", (team["id"],))
    score = (base or {}).get("score") or 0
    rows = db.all("SELECT ai_rank, ai_score, deep FROM ranking WHERE event_id = ? AND ai_rank > 0 ORDER BY ai_rank", (event["id"],))
    place = next((r["ai_rank"] for r in rows if (r["ai_score"] or 0) < score), (rows[-1]["ai_rank"] + 1) if rows else 1)
    deep_n = sum(1 for r in rows if r["deep"])
    deep = 1 if team["repo_url"] and place <= deep_n else 0
    db.run("UPDATE ranking SET ai_rank = ai_rank + 1 WHERE event_id = ? AND ai_rank >= ?", (event["id"], place))
    db.insert("ranking", {"event_id": event["id"], "team_id": team["id"], "ai_rank": place, "ai_score": score, "base_score": score,
                          "reason": "Checked after the other teams; placed by its first report.", "deep": deep, "pick": 0,
                          "human_rank": 0, "moved_by": "", "moved_at": "", "created_at": now()})
    if deep:
        db.insert("shortlist", {"event_id": event["id"], "team_id": team["id"], "rank": place, "reason": "Checked after the other teams.",
                                "picked_by": "model", "created_at": now()})
        enqueue(db, "deep", event["id"], team["id"], dedupe=f"deep:{team['id']}")


def empty_report(summary: str, flag: str) -> dict:
    return {"plain_summary": summary, "what_it_does": "", "who_it_is_for": "", "how_it_works": [], "architecture": {"components": [], "links": []},
            "techniques": [], "claims": [], "checks": [{"title": "A repository was submitted", "criterion": "", "verdict": "fail",
                                                        "evidence": summary, "confidence": "high"}],
            "criteria": [], "rules": [], "flags": [{"kind": flag, "detail": summary, "severity": "warn"}], "strengths": [],
            "weaknesses": [summary], "questions": ["Where is your code?", "What did you build during the event?", "Can you show it working now?"],
            "confidence": "high", "confidence_note": ""}


def score_of(setup: dict, body: dict) -> int:
    """0-100 from the model's per-criterion 0-10 scores and the ORGANIZER's weights (unscored criteria are left out)."""
    by_name = {str(c.get("name", "")).strip().lower(): c for c in body.get("criteria") or []}
    total_w = got = 0.0
    for c in setup["criteria"]:
        hit = by_name.get(c["name"].strip().lower())
        if hit is None or c["weight"] <= 0:
            continue
        try:
            s = max(0.0, min(10.0, float(hit.get("score", 0))))
        except (TypeError, ValueError):
            continue
        total_w += c["weight"]
        got += c["weight"] * s / 10
    return round(100 * got / total_w) if total_w else 0


def save_report(db: DB, event: dict, setup: dict, team: dict, kind: str, body: dict, model: str) -> dict:
    version = (db.value("SELECT MAX(version) AS n FROM reports WHERE team_id = ? AND kind = ?", (team["id"], kind), 0) or 0) + 1
    report = db.insert("reports", {"id": new_id(), "team_id": team["id"], "phase_id": "", "kind": kind, "version": version,
                                   "score": score_of(setup, body), "confidence": str(body.get("confidence", "medium"))[:10],
                                   "body": json.dumps(body, ensure_ascii=False)[:200_000], "model": model, "created_at": now()})
    crit = {c["name"].lower(): c["id"] for c in setup["criteria"]}
    for pos, c in enumerate((body.get("checks") or [])[:40]):
        verdict = c.get("verdict") if c.get("verdict") in ("pass", "partial", "fail", "not_applicable") else "partial"
        db.insert("checks", {"id": new_id(), "report_id": report["id"], "criterion_id": crit.get(str(c.get("criterion", "")).lower(), ""),
                             "field_id": "", "title": str(c.get("title", ""))[:300], "verdict": "na" if verdict == "not_applicable" else verdict,
                             "evidence": json.dumps(c.get("evidence", ""))[:3000], "confidence": str(c.get("confidence", "medium"))[:10],
                             "position": pos})
    return report


def latest_reports(db: DB, event_id: str) -> dict:
    """{team_id: its latest report} for every team of an event in ONE query (the deep review wins, then the newest version).
    Replaces one query per team on the ranking pages: with 200 teams that was 200 round trips to the database."""
    best: dict = {}
    for r in db.all("SELECT r.* FROM reports r JOIN teams t ON t.id = r.team_id WHERE t.event_id = ?", (event_id,)):
        key = (0 if r["kind"] == "deep" else 1, -(r["version"] or 0))
        cur = best.get(r["team_id"])
        if cur is None or key < cur[0]:
            best[r["team_id"]] = (key, r)
    out = {}
    for tid, (_k, r) in best.items():
        r = dict(r)
        r["data"] = json.loads(r["body"] or "{}")
        out[tid] = r
    return out


def latest_report(db: DB, team_id: str) -> dict | None:
    r = db.one("SELECT * FROM reports WHERE team_id = ? ORDER BY CASE kind WHEN 'deep' THEN 0 ELSE 1 END, version DESC", (team_id,))
    if r:
        r["data"] = json.loads(r["body"] or "{}")
    return r


# ---------------------------------------------------------------- the ranking (Sonnet reads every report)
RANK_GROUP = 25          # cards Sonnet ranks in one go
RANK_SHIFT = 15          # Sonnet may move a team's ranking score at most this far from its first-report score
MERGE_WINDOW = 25        # teams each side of the deep-review cut-off that Sonnet ranks again side by side


def shortlist_size(db: DB, event: dict, eligible: int) -> int:
    """N, the organizer's number of deep reviews (or the default from their prizes). Only limited by how many teams there are."""
    from . import quote
    return max(1, min(eligible, quote.deep_count(ev.load(db, event), eligible)))


def _name(row: dict) -> str:
    return (row.get("project_name") or row.get("name") or "").lower()


def job_rank(db: DB, job: dict) -> None:
    """Every team gets a place, 1 to the last. Teams are dealt into groups of 25 that each span the whole score range, Sonnet
    ranks each group, the groups are merged by ranking score (ties: the first-report score, then the name), and the teams around
    the deep-review cut-off are ranked once more together. Sonnet can move a score by at most RANK_SHIFT, so its order always
    stays checked against the scores. The top N then get the deep review."""
    from . import quote
    event = _event(db, job)
    setup = ev.load(db, event)
    no_ai = bool(json.loads(job.get("payload") or "{}").get("no_ai"))      # 11 Dec (audit BUG-027): the model is down
    rows = db.all("SELECT t.*, r.score, r.confidence, r.body FROM teams t JOIN reports r ON r.team_id = t.id AND r.kind = 'base' "
                  "WHERE t.event_id = ? AND t.status = 'active' AND r.version = (SELECT MAX(version) FROM reports WHERE team_id = t.id AND kind = 'base')",
                  (event["id"],))
    if not rows:
        enqueue(db, "finish", event["id"], dedupe=f"finish:{event['id']}")
        return
    eligible = sorted([r for r in rows if r["repo_url"]], key=lambda r: (-r["score"], _name(r)))
    no_repo = sorted([r for r in rows if not r["repo_url"]], key=_name)
    ids = {f"T{i + 1:03d}": r for i, r in enumerate(eligible)}
    keys = list(ids)
    n = shortlist_size(db, event, len(eligible)) if eligible else 0
    rb = prompts.rulebook(setup, {}, _hours(event))
    adjusted: dict[str, tuple[int, str]] = {}
    if keys:
        groups = math.ceil(len(keys) / RANK_GROUP)
        parts = [keys[gi::groups] for gi in range(groups)]                         # every group spans the whole range
        if groups == 1:
            adjusted.update(_rank_group(db, event, rb, ids, parts[0], no_ai))
        elif no_ai:
            for part in parts:
                adjusted.update(_rank_group(db, event, rb, ids, part, True))
        else:                                                                      # the groups are ranked at the same time
            db.commit()
            with ThreadPoolExecutor(max_workers=min(8, groups)) as pool:
                for got in pool.map(lambda part: _rank_group_own_db(event, rb, ids, part), parts):
                    adjusted.update(got)
    order = sorted(keys, key=lambda k: (-adjusted[k][0], -ids[k]["score"], _name(ids[k])))
    if len(keys) > RANK_GROUP:                                                     # merge: the cut-off, decided side by side
        lo, hi = max(0, n - MERGE_WINDOW), min(len(order), n + MERGE_WINDOW)
        window = order[lo:hi]
        again = _rank_group(db, event, rb, ids, window, no_ai)
        for k, v in again.items():
            adjusted[k] = (v[0], v[1] or adjusted[k][1])
        order[lo:hi] = sorted(window, key=lambda k: (-adjusted[k][0], -ids[k]["score"], window.index(k)))
    k_picks = quote.top_picks(setup)
    db.run("DELETE FROM ranking WHERE event_id = ?", (event["id"],))
    db.run("DELETE FROM shortlist WHERE event_id = ?", (event["id"],))
    for rank, key in enumerate(order, start=1):
        row, (score, reason) = ids[key], adjusted[key]
        db.insert("ranking", {"event_id": event["id"], "team_id": row["id"], "ai_rank": rank, "ai_score": score, "base_score": row["score"],
                              "reason": reason[:400], "deep": 1 if rank <= n else 0, "pick": 1 if rank <= k_picks else 0,
                              "human_rank": 0, "moved_by": "", "moved_at": "", "created_at": now()})
        if rank <= n:
            db.insert("shortlist", {"event_id": event["id"], "team_id": row["id"], "rank": rank, "reason": reason[:400],
                                    "picked_by": "model", "created_at": now()})
            enqueue(db, "deep", event["id"], row["id"], dedupe=f"deep:{row['id']}")
    for rank, row in enumerate(no_repo, start=len(order) + 1):
        db.insert("ranking", {"event_id": event["id"], "team_id": row["id"], "ai_rank": rank, "ai_score": 0, "base_score": row["score"],
                              "reason": "No GitHub repository was given, so nothing could be checked.", "deep": 0, "pick": 0,
                              "human_rank": 0, "moved_by": "", "moved_at": "", "created_at": now()})
    if not n:
        enqueue(db, "finish", event["id"], dedupe=f"finish:{event['id']}")


def _card(key: str, row: dict) -> dict:
    body = json.loads(row["body"] or "{}")
    checks = body.get("checks") or []
    return {"team": key, "project": row["project_name"] or row["name"], "score": row["score"], "confidence": row["confidence"],
            "summary": str(body.get("plain_summary", ""))[:300], "strengths": body.get("strengths", [])[:3],
            "weaknesses": body.get("weaknesses", [])[:3], "flags": [f.get("kind") for f in body.get("flags", [])][:5],
            "checks_passed": f"{sum(c.get('verdict') == 'pass' for c in checks)}/{len(checks)}"}


def clamp_shift(base: int, wanted) -> int:
    """The ranking score the model asked for, held within RANK_SHIFT of the first report's score and within 0-100."""
    try:
        wanted = int(round(float(wanted)))
    except (TypeError, ValueError):
        return base
    return max(0, min(100, base - RANK_SHIFT if wanted < base - RANK_SHIFT else min(wanted, base + RANK_SHIFT)))


def _rank_group_own_db(event, rb, ids, group):
    own = DB(kind="engine")
    try:
        got = _rank_group(own, event, rb, ids, group)
        own.commit()
        return got
    finally:
        own.close()


def _rank_group(db, event, rb, ids: dict, group: list[str], no_ai: bool = False) -> dict[str, tuple[int, str]]:
    """Sonnet's ranking score and reason for each team of the group. A team the model leaves out keeps its first score.
    no_ai: the model failed for good, so the order is the first reports' scores (computed in code from the criteria)."""
    if no_ai:
        return {k: (int(ids[k]["score"]), "Ordered by the first report's score: Arbiter's ranking model was unavailable.") for k in group}
    cards = [_card(k, ids[k]) for k in group]
    system, user = prompts.rank_prompt(rb, cards, RANK_SHIFT)
    out = ai.call(db, event=event, team_id="", step="rank", role="select", system=system, user=user, max_tokens=300 + 80 * len(group),
                  demo=lambda: {"ranking": [{"team": c["team"], "score": c["score"], "reason": "Ranked by the first report's score."}
                                            for c in sorted(cards, key=lambda c: -c["score"])]})
    got: dict[str, tuple[int, str]] = {}
    for item in out["data"].get("ranking") or []:
        key = str(item.get("team", ""))
        if key in group and key not in got:
            got[key] = (clamp_shift(int(ids[key]["score"]), item.get("score")), str(item.get("reason", ""))[:400])
    for key in group:
        got.setdefault(key, (int(ids[key]["score"]), ""))
    return got


# ---------------------------------------------------------------- the deep review (Sonnet) and the finish
def job_deep(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    setup, repo, rb, tb, fb = _inputs(db, event, team)
    first = latest_report(db, team["id"])
    from . import quote
    short = quote.short_deep(setup)                       # only when the founders' quote chose the shorter deep review
    bare_system, bare_user = prompts.deep_prompt(rb, tb, fb, (first or {}).get("data", {}), [], 0, short=short)
    files, omitted, names = _code(team, repo, deep_code_budget(len(bare_system) + len(bare_user)), names=True)
    system, user = prompts.deep_prompt(rb, tb, fb, (first or {}).get("data", {}), files, omitted, short=short, omitted_names=names)
    out = ai.call(db, event=event, team_id=team["id"], step="deep", role="deep", system=system, user=user,
                  max_tokens=6000 if short else 16000,
                  demo=lambda: {**(first or {}).get("data", {}), "corrections": [], "judge_brief": {
                      **((first or {}).get("data", {}).get("brief") or {}),
                      "what_doesnt": (((first or {}).get("data", {}).get("brief") or {}).get("what_doesnt") or [])
                      + ["Demo mode: the deep review was not run by a model."]}})
    body = {**(first or {}).get("data", {}), **out["data"]} if short else out["data"]
    save_report(db, event, setup, team, "deep", body, out["model"])
    if json.loads(_event(db, job).get("settings") or "{}").get("reports_ready"):
        order_top(db, event)                                                  # a late deep review: the picks are re-ordered too


def order_top(db: DB, event: dict) -> None:
    """The deep reviews' scores order the top N (ties keep the ranking's order); the first K of them are Arbiter's picks."""
    from . import quote
    top = db.all("SELECT g.team_id, g.ai_rank, (SELECT r.score FROM reports r WHERE r.team_id = g.team_id AND r.kind = 'deep' "
                 "ORDER BY r.version DESC LIMIT 1) AS deep_score FROM ranking g WHERE g.event_id = ? AND g.deep = 1", (event["id"],))
    top.sort(key=lambda r: (-(r["deep_score"] if r["deep_score"] is not None else -1), r["ai_rank"]))
    k_picks = quote.top_picks(ev.load(db, event))
    for rank, r in enumerate(top, start=1):
        db.run("UPDATE ranking SET ai_rank = ?, pick = ? WHERE event_id = ? AND team_id = ?",
               (rank, 1 if rank <= k_picks else 0, event["id"], r["team_id"]))
        db.run("UPDATE shortlist SET rank = ? WHERE event_id = ? AND team_id = ?", (rank, event["id"], r["team_id"]))


def job_finish(db: DB, job: dict) -> None:
    """The deep reviews' scores order the top N (ties keep the ranking's order); the first K of them are Arbiter's picks."""
    event = _event(db, job)
    order_top(db, event)
    for t in db.all("SELECT id FROM teams WHERE event_id = ?", (event["id"],)):
        sha = get_facts(db, t["id"], "repo").get("sha", "")
        if sha:
            github.forget_tarball(sha)
    for t in db.all("SELECT id FROM teams WHERE event_id = ? AND status = 'active'", (event["id"],)):
        enqueue(db, "write", event["id"], t["id"], dedupe=f"write:{t['id']}")      # the judges' explanation (27 Nov)
    settings = json.loads(event.get("settings") or "{}")
    settings["reports_ready"] = now()
    db.update("events", {"id": event["id"]}, {"settings": json.dumps(settings), "updated_at": now()})
    org = db.one("SELECT * FROM organizations WHERE id = ?", (event["org_id"],))
    people = [m["email"] for m in db.all("SELECT u.email FROM org_members m JOIN users u ON u.id = m.user_id WHERE m.org_id = ?", (org["id"],))]
    for email in people:
        mail.send(db, email, f"{event['name']}: the reports are ready",
                  f"Arbiter has read and checked every team of {event['name']}. Teams, reports and the recommended shortlist: "
                  f"{mail.base_url()}/org/{org['slug']}/e/{event['slug']}/teams", kind="reports_ready", org_id=org["id"], event_id=event["id"])
    for j in db.all("SELECT email FROM event_judges WHERE event_id = ?", (event["id"],)):
        mail.send(db, j["email"], f"{event['name']}: your judging room is ready",
                  f"The recommended teams and a short report on each are waiting for you: {mail.base_url()}/judge/{event['slug']}",
                  kind="reports_ready", org_id=org["id"], event_id=event["id"])


def _after_failure(db: DB, job: dict) -> None:
    """A step failed for good: keep the pipeline moving so one broken repository never blocks the judges."""
    if job["kind"] == "rank" and not json.loads(job.get("payload") or "{}").get("no_ai"):
        # 11 Dec (audit BUG-027): with the model down the judges still get an order, from the scores, instead of none
        enqueue(db, "rank", job["event_id"], payload={"no_ai": True}, dedupe=f"rank:{job['event_id']}")
        return
    if not job["team_id"]:
        return
    nxt = {"facts": "review", "build": "review", "build_poll": "review", "vision": "review"}.get(job["kind"])
    if nxt:
        enqueue(db, nxt, job["event_id"], job["team_id"], dedupe=f"{nxt}:{job['team_id']}")
    elif job["kind"] == "review":
        team = db.one("SELECT * FROM teams WHERE id = ?", (job["team_id"],))
        event = db.one("SELECT * FROM events WHERE id = ?", (job["event_id"],))
        body = empty_report("Arbiter could not finish this team's report (" + job["last_error"].split("\n")[0][:120] + ").", "other")
        body["checks"] = []
        from .progress import plain_error
        why = plain_error(job["last_error"]).replace("; Arbiter will try again", "").rstrip(".") + "."
        body["unchecked"] = why                                  # 1 Dec: the judges are told to check this team themselves
        save_report(db, event, ev.load(db, event), team, "base", body, "none")


# ---------------------------------------------------------------- demo answers (laptop, no AI key)
def demo_report(db: DB, setup: dict, team: dict) -> dict:
    repo, build, browser = get_facts(db, team["id"], "repo"), get_facts(db, team["id"], "build"), get_facts(db, team["id"], "browser")
    commits = get_facts(db, team["id"], "commits")
    works = bool(browser.get("ok")) or bool(build.get("passed"))
    base = 7 if works else 5
    crit = [{"name": c["name"], "score": max(2, min(9, base + (len(c["name"]) % 3) - 1)), "reason": "Demo mode: estimated from the facts."}
            for c in setup["criteria"]]
    flags = []
    if commits.get("lines_before_start", 0) > 500:
        flags.append({"kind": "prior_code", "detail": f"{commits['lines_before_start']} lines were committed before the start.", "severity": "warn"})
    if repo.get("secrets_committed"):
        flags.append({"kind": "secrets", "detail": "A secret key appears to be committed in the repository.", "severity": "warn"})
    name = team.get('project_name') or team['name']
    return {"plain_summary": f"{name}: {team.get('tagline') or 'a hackathon project'}. (Demo report.)",
            "brief": {"what_it_is": [f"{name}: {team.get('tagline') or 'a hackathon project'}."],
                      "what_works": (["The code builds and its tests pass."] if build.get("passed") else [])
                      + (["The live site opens."] if browser.get("ok") else []),
                      "what_doesnt": [f["detail"] for f in flags] or ["Demo mode: no AI model read the code."]},
            "glossary": [],
            "what_it_does": team.get("own_idea") or team.get("tagline") or "", "who_it_is_for": "",
            "how_it_works": ["Opens the live site.", "Uses the main feature.", "Sees the result."] if browser.get("ok") else [],
            "architecture": {"components": [{"id": f"c{i}", "name": s, "kind": "other", "tech": s}
                                                                 for i, s in enumerate(repo.get("stack", [])[:5])], "links": []},
            "techniques": [], "claims": [], "checks": [
                {"title": "The code builds and its tests pass", "criterion": "", "verdict": "pass" if build.get("passed") else ("fail" if build.get("ran") else "not_applicable"),
                 "evidence": build.get("why", "") or "build results", "confidence": "high"},
                {"title": "The live site opens", "criterion": "", "verdict": "pass" if browser.get("ok") else "not_applicable",
                 "evidence": team.get("live_url") or "no live link", "confidence": "medium"}],
            "criteria": crit, "rules": [], "flags": flags, "strengths": [], "weaknesses": [],
            "questions": ["What was the hardest part to build?", "Who is the first real user?", "What would you build next?"],
            "confidence": "low", "confidence_note": "Demo mode: no AI model was used."}


def job_write(db: DB, job: dict) -> None:
    from . import writer
    writer.job_write(db, job)


HANDLERS = {"watch": job_watch, "freeze": job_freeze, "facts": job_facts, "build": job_build, "build_poll": job_build_poll,
            "vision": job_vision, "review": job_review, "rank": job_rank, "shortlist": job_rank, "deep": job_deep, "finish": job_finish,
            "write": job_write}
