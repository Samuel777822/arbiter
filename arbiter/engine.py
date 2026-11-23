"""The engine: a job queue, the clock that moves hackathons along, and every step from the first commit to the judges' room.

  tick():  ready -> live when the event starts · every 30 min while live: 'watch' each team · each deadline: 'freeze' each team
           at its deadline commit · after the last deadline: live -> judging and 'facts' for every team
  facts -> build (GitHub Actions) -> build_poll -> vision (Haiku) -> review (DeepSeek) -> when all reviewed: shortlist (Sonnet)
  -> deep (Sonnet) for each shortlisted team -> finish: reports ready, organizers and judges told.

Fairness: code is judged exactly as it was at the deadline commit; anything later is shown separately. The score is computed
here from the organizer's weights, never made up by a model."""
from __future__ import annotations

import json
import math
import traceback
from datetime import datetime, timedelta, timezone

from . import ai, clock, events as ev, github, mail, prompts, runner, snapshot, teams as tm
from .db import DB, new_id, now

REVIEW_CODE_CHARS = 220_000          # ≈ 55K tokens: fits DeepSeek cheaply and stays under Haiku's 100K fallback limit
DEEP_CODE_CHARS = 420_000            # ≈ 105K tokens for Sonnet's deep review
WATCH_EVERY_MIN = 30
JUDGING_GRACE_MIN = 10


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


def run_due(db: DB, max_jobs: int = 50) -> int:
    """Run queued jobs whose time has come, oldest first. Each job commits on its own; a failing job retries 3 times."""
    done = 0
    while done < max_jobs:
        stamp = clock.utcnow().isoformat(timespec="seconds")
        job = db.one("SELECT * FROM jobs WHERE status = 'queued' AND run_at <= ? ORDER BY run_at, created_at LIMIT 1", (stamp,))
        if not job:
            break
        db.update("jobs", {"id": job["id"]}, {"status": "running", "attempts": job["attempts"] + 1,
                                              "lease_until": (clock.utcnow() + timedelta(minutes=30)).isoformat(timespec="seconds")})
        db.commit()
        try:
            HANDLERS[job["kind"]](db, job)
            db.update("jobs", {"id": job["id"]}, {"status": "done", "finished_at": now(), "last_error": ""})
        except Exception as exc:                                       # one team's failure never stops the others
            db.rollback()
            retry = job["attempts"] + 1 < 3 and not isinstance(exc, PermanentError)
            when = (clock.utcnow() + timedelta(minutes=2 * (job["attempts"] + 1))).isoformat(timespec="seconds")
            message = f"{type(exc).__name__}: {exc}"[:500]
            db.update("jobs", {"id": job["id"]}, {"status": "queued" if retry else "failed", "run_at": when if retry else job["run_at"],
                                                  "last_error": message + "\n" + traceback.format_exc()[-800:]})
            if not retry:
                _after_failure(db, {**job, "last_error": message})
        db.commit()
        done += 1
    return done


class PermanentError(RuntimeError):
    """Retrying will not help (e.g. the repository is gone)."""


# ---------------------------------------------------------------- the clock
def tick(db: DB) -> None:
    for e in db.all("SELECT e.* FROM events e JOIN organizations o ON o.id = e.org_id WHERE o.status = 'approved' "
                    "AND e.status IN ('ready', 'live', 'judging')"):
        tzn = e["timezone"] or "Asia/Kolkata"
        if e["status"] == "ready" and e["starts_at"] and clock.passed(e["starts_at"], tzn):
            db.update("events", {"id": e["id"]}, {"status": "live", "updated_at": now()})
            e["status"] = "live"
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
                start_judging(db, e)
    db.commit()


def start_judging(db: DB, event: dict) -> None:
    db.update("events", {"id": event["id"]}, {"status": "judging", "updated_at": now()})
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
                                        "features": d.get("features", [])[:20], "concerns": d.get("concerns", [])[:10], "log": log})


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
    sha = frozen_sha(db, event, team)
    if not sha:
        phase = final_phase(db, event)
        found = github.commits(owner, repo, until=clock.utc_iso(phase["deadline"] if phase else event["ends_at"], event["timezone"]), max_commits=1)
        sha = found[0]["sha"] if found else ""
        if phase:
            db.update("submissions", {"id": tm.submission(db, team, phase)["id"]}, {"deadline_commit_sha": sha})
    end = clock.to_utc(event["ends_at"], event["timezone"])
    everything = github.commits(owner, repo, until=((end + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ") if end else ""), max_commits=400)
    for c in everything[:25] + everything[-3:]:                                   # newest and the very first: their sizes
        try:
            c.update({k: v for k, v in github.commit_stats(owner, repo, c["sha"]).items() if k in ("additions", "deletions", "files")})
        except github.GitHubError:
            pass
    _store_commits(db, event, team, everything)
    put_facts(db, team["id"], "commits", commit_facts(db, event, team, info))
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
def job_build(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    sha = get_facts(db, team["id"], "repo").get("sha", "")
    if not github.runner_repo() or not sha:
        put_facts(db, team["id"], "build", {"ran": False, "why": "The test runner is not set up yet." if sha else "No code to build."})
        enqueue(db, "review", event["id"], team["id"], dedupe=f"review:{team['id']}")
        return
    run_id = f"{team['id'][:8]}-{sha[:7]}-{new_id()[:6]}"
    code_url = ""
    if (get_facts(db, team["id"], "repo").get("info") or {}).get("private"):
        owner, repo = _repo(team)
        code_url = github.code_download_url(owner, repo, sha)        # expires in minutes; no token is stored on the runner
    github.dispatch_check(run_id=run_id, repo_url=team["repo_url"], sha=sha, live_url=team["live_url"], code_url=code_url)
    enqueue(db, "build_poll", event["id"], team["id"], {"run_id": run_id, "tries": 0, "private": bool(code_url)}, delay_s=60)


def job_build_poll(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    payload = json.loads(job["payload"])
    run = github.find_check(payload["run_id"])
    if not run or run["status"] != "completed":
        if payload["tries"] >= 25:                                                  # ~25 minutes: give up on this check
            put_facts(db, team["id"], "build", {"ran": False, "why": "GitHub did not finish the check in time."})
            enqueue(db, "review", event["id"], team["id"], dedupe=f"review:{team['id']}")
            return
        enqueue(db, "build_poll", event["id"], team["id"], {**payload, "tries": payload["tries"] + 1}, delay_s=60)
        return
    art = runner.read_artifact(github.check_artifact(run["id"]) or b"")
    if payload.get("private"):
        github.delete_check_logs(run["id"])
    put_facts(db, team["id"], "build", runner.summarize_build(art["results"]) if art["results"] else
              {"ran": False, "why": "The check ran but produced no results."})
    browser = dict(art["browser"])
    for view, png in art["screens"].items():
        key = f"{event['id']}/{team['id']}/screen-{view}.png"
        path = tm.upload_root() / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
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
        if key and (tm.upload_root() / key).is_file():
            parts.append({"type": "text", "text": f"{view} screenshot:"})
            parts.append(ai.image_part((tm.upload_root() / key).read_bytes()))
    if parts:
        system, text = prompts.vision_prompt(prompts.rulebook(ev.load(db, event), team, _hours(event)), _project_line(team), browser)
        out = ai.call(db, event=event, team_id=team["id"], step="vision", role="vision", system=system,
                      user=[{"type": "text", "text": text}] + parts, max_tokens=700,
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
    return setup, repo, rb, tb, fb


def _code(team: dict, repo: dict, budget: int):
    if not repo.get("sha"):
        return [], 0
    owner, name = _repo(team)
    snap = snapshot.read_tarball(github.tarball(owner, name, repo["sha"]))
    files = snapshot.pick_files(snap, budget)
    return files, max(0, len(snap["files"]) - len(files))


def job_review(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    setup, repo, rb, tb, fb = _inputs(db, event, team)
    if repo.get("missing"):
        body = empty_report("This team did not give a GitHub repository, so nothing could be checked.", "missing_repo")
        save_report(db, event, setup, team, "base", body, "none")
    else:
        files, omitted = _code(team, repo, REVIEW_CODE_CHARS)
        system, user = prompts.review_prompt(rb, tb, fb, files, omitted)
        out = ai.call(db, event=event, team_id=team["id"], step="review", role="review", system=system, user=user, max_tokens=6000,
                      demo=lambda: demo_report(db, setup, team))
        save_report(db, event, setup, team, "base", out["data"], out["model"])
    if not db.one("SELECT 1 AS x FROM teams t WHERE t.event_id = ? AND t.status = 'active' AND NOT EXISTS "
                  "(SELECT 1 FROM reports r WHERE r.team_id = t.id AND r.kind = 'base')", (event["id"],)):
        enqueue(db, "shortlist", event["id"], dedupe=f"shortlist:{event['id']}")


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


def latest_report(db: DB, team_id: str) -> dict | None:
    r = db.one("SELECT * FROM reports WHERE team_id = ? ORDER BY CASE kind WHEN 'deep' THEN 0 ELSE 1 END, version DESC", (team_id,))
    if r:
        r["data"] = json.loads(r["body"] or "{}")
    return r


# ---------------------------------------------------------------- the shortlist (Sonnet reads every report)
def shortlist_size(db: DB, event: dict, eligible: int) -> int:
    from . import quote
    n = event["max_deep_reviews"] or quote.shortlist_size(ev.load(db, event), eligible)
    return max(1, min(eligible, n))


def job_shortlist(db: DB, job: dict) -> None:
    event = _event(db, job)
    setup = ev.load(db, event)
    rows = db.all("SELECT t.*, r.score, r.confidence, r.body FROM teams t JOIN reports r ON r.team_id = t.id AND r.kind = 'base' "
                  "WHERE t.event_id = ? AND t.status = 'active' AND r.version = (SELECT MAX(version) FROM reports WHERE team_id = t.id AND kind = 'base')",
                  (event["id"],))
    eligible = [r for r in rows if r["repo_url"]]
    if not eligible:
        enqueue(db, "finish", event["id"], dedupe=f"finish:{event['id']}")
        return
    n = shortlist_size(db, event, len(eligible))
    ranked = sorted(eligible, key=lambda r: -r["score"])
    ids = {f"T{i + 1:03d}": r for i, r in enumerate(ranked)}
    rb = prompts.rulebook(setup, {}, _hours(event))
    if len(ranked) <= n:
        picks = {k: "" for k in ids}                          # everyone is reviewed: the page shows each team's own summary
    else:
        candidates: dict[str, str] = {}
        keys = list(ids)
        groups = [keys[i:i + 25] for i in range(0, len(keys), 25)]
        per_group = max(1, math.ceil(n * 1.5 / len(groups)))
        for group in groups:
            cards = [_card(k, ids[k]) for k in group]
            want = min(len(group), per_group)
            got = _select(db, event, rb, cards, want, ranked=group)
            candidates.update(got)
        if len(candidates) > n:
            cards = [_card(k, ids[k]) for k in candidates]
            final = _select(db, event, rb, cards, n, ranked=list(candidates))
            picks = {k: final.get(k) or candidates[k] for k in final}
        else:
            picks = candidates
        for k in keys:                                          # top-scored teams fill any gap the model left
            if len(picks) >= n:
                break
            picks.setdefault(k, "High score in the first report.")
    db.run("DELETE FROM shortlist WHERE event_id = ?", (event["id"],))
    for rank, k in enumerate(sorted(picks, key=lambda k: -ids[k]["score"])[:n], start=1):
        db.insert("shortlist", {"event_id": event["id"], "team_id": ids[k]["id"], "rank": rank, "reason": str(picks[k])[:400],
                                "picked_by": "model", "created_at": now()})
        enqueue(db, "deep", event["id"], ids[k]["id"], dedupe=f"deep:{ids[k]['id']}")


def _card(key: str, row: dict) -> dict:
    body = json.loads(row["body"] or "{}")
    checks = body.get("checks") or []
    return {"team": key, "project": row["project_name"] or row["name"], "score": row["score"], "confidence": row["confidence"],
            "summary": str(body.get("plain_summary", ""))[:300], "strengths": body.get("strengths", [])[:3],
            "weaknesses": body.get("weaknesses", [])[:3], "flags": [f.get("kind") for f in body.get("flags", [])][:5],
            "checks_passed": f"{sum(c.get('verdict') == 'pass' for c in checks)}/{len(checks)}"}


def _select(db, event, rb, cards, want, ranked):
    system, user = prompts.select_prompt(rb, cards, want)
    out = ai.call(db, event=event, team_id="", step="shortlist", role="select", system=system, user=user, max_tokens=2500,
                  demo=lambda: {"picks": [{"team": k, "reason": "High score in the first report."} for k in ranked[:want]]})
    valid = {c["team"] for c in cards}
    return {str(p.get("team")): str(p.get("reason", "")) for p in out["data"].get("picks", []) if str(p.get("team")) in valid}


# ---------------------------------------------------------------- the deep review (Sonnet) and the finish
def job_deep(db: DB, job: dict) -> None:
    event, team = _event(db, job), _team(db, job)
    setup, repo, rb, tb, fb = _inputs(db, event, team)
    first = latest_report(db, team["id"])
    files, omitted = _code(team, repo, DEEP_CODE_CHARS)
    system, user = prompts.deep_prompt(rb, tb, fb, (first or {}).get("data", {}), files, omitted)
    out = ai.call(db, event=event, team_id=team["id"], step="deep", role="deep", system=system, user=user, max_tokens=9000,
                  demo=lambda: {**(first or {}).get("data", {}), "judge_brief": "Demo mode: the deep review was not run by a model.",
                                "corrections": []})
    save_report(db, event, setup, team, "deep", out["data"], out["model"])
    if not db.one("SELECT 1 AS x FROM shortlist s WHERE s.event_id = ? AND NOT EXISTS "
                  "(SELECT 1 FROM reports r WHERE r.team_id = s.team_id AND r.kind = 'deep')", (event["id"],)):
        enqueue(db, "finish", event["id"], dedupe=f"finish:{event['id']}")


def job_finish(db: DB, job: dict) -> None:
    event = _event(db, job)
    rows = db.all("SELECT s.team_id, r.score FROM shortlist s LEFT JOIN reports r ON r.team_id = s.team_id AND r.kind = 'deep' "
                  "WHERE s.event_id = ? ORDER BY r.score DESC", (event["id"],))
    for rank, r in enumerate(rows, start=1):
        db.run("UPDATE shortlist SET rank = ? WHERE event_id = ? AND team_id = ?", (rank, event["id"], r["team_id"]))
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
        save_report(db, event, ev.load(db, event), team, "base", body, "none")
        if not db.one("SELECT 1 AS x FROM teams t WHERE t.event_id = ? AND t.status = 'active' AND NOT EXISTS "
                      "(SELECT 1 FROM reports r WHERE r.team_id = t.id AND r.kind = 'base')", (job["event_id"],)):
            enqueue(db, "shortlist", job["event_id"], dedupe=f"shortlist:{job['event_id']}")
    elif job["kind"] == "deep":
        if not db.one("SELECT 1 AS x FROM shortlist s WHERE s.event_id = ? AND NOT EXISTS (SELECT 1 FROM reports r WHERE r.team_id = s.team_id "
                      "AND r.kind = 'deep') AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.team_id = s.team_id AND j.kind = 'deep' AND j.status = 'failed')",
                      (job["event_id"],)):
            enqueue(db, "finish", job["event_id"], dedupe=f"finish:{job['event_id']}")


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
    return {"plain_summary": f"{team.get('project_name') or team['name']}: {team.get('tagline') or 'a hackathon project'}. (Demo report.)",
            "what_it_does": team.get("own_idea") or team.get("tagline") or "", "who_it_is_for": "",
            "how_it_works": [], "architecture": {"components": [{"id": f"c{i}", "name": s, "kind": "other", "tech": s}
                                                                 for i, s in enumerate(repo.get("stack", [])[:5])], "links": []},
            "techniques": [], "claims": [], "checks": [
                {"title": "The code builds and its tests pass", "criterion": "", "verdict": "pass" if build.get("passed") else ("fail" if build.get("ran") else "not_applicable"),
                 "evidence": build.get("why", "") or "build results", "confidence": "high"},
                {"title": "The live site opens", "criterion": "", "verdict": "pass" if browser.get("ok") else "not_applicable",
                 "evidence": team.get("live_url") or "no live link", "confidence": "medium"}],
            "criteria": crit, "rules": [], "flags": flags, "strengths": [], "weaknesses": [],
            "questions": ["What was the hardest part to build?", "Who is the first real user?", "What would you build next?"],
            "confidence": "low", "confidence_note": "Demo mode: no AI model was used."}


HANDLERS = {"watch": job_watch, "freeze": job_freeze, "facts": job_facts, "build": job_build, "build_poll": job_build_poll,
            "vision": job_vision, "review": job_review, "shortlist": job_shortlist, "deep": job_deep, "finish": job_finish}
