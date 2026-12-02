"""Reading teams' GitHub repositories, and running checks on GitHub Actions. Read-only towards teams: Arbiter never writes to
a team's repository. One token (ARBITER_GITHUB_TOKEN) gives 5,000 requests an hour; without it public repos still work at 60.

All HTTP goes through `request()`, which tests replace with a fake GitHub."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote

import httpx

API = "https://api.github.com"
CALLS: Counter = Counter()            # GitHub API calls made by this process, by kind (to stay inside 5,000 an hour)
_calls_lock = threading.Lock()


def _count(kind: str) -> None:
    with _calls_lock:
        CALLS[kind] += 1


class GitHubError(RuntimeError):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def _headers() -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Arbiter"}
    token = os.getenv("ARBITER_GITHUB_TOKEN", "").strip()
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def request(method: str, url: str, *, params=None, json=None, raw: bool = False):
    """One GitHub call. Returns parsed JSON, or bytes when raw. Raises GitHubError with the status on failure."""
    _count(method)
    try:
        with httpx.Client(headers=_headers(), timeout=httpx.Timeout(60, connect=10), follow_redirects=raw) as client:
            resp = client.request(method, url if url.startswith("http") else API + url, params=params, json=json)
    except httpx.HTTPError as exc:
        raise GitHubError(f"GitHub could not be reached ({type(exc).__name__})") from None
    if resp.status_code >= 400:
        raise GitHubError({404: "Repository or commit not found (private, renamed or deleted?)",
                           409: "The repository is empty (nothing has been pushed to it)",
                           403: "GitHub refused (rate limit or no access)", 401: "GitHub token is invalid"}.get(
                               resp.status_code, f"GitHub error {resp.status_code}"), resp.status_code)
    if raw:
        return resp.content
    return resp.json() if resp.content else {}


def _r(owner: str, repo: str) -> str:
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"


def repo_info(owner: str, repo: str) -> dict:
    d = request("GET", _r(owner, repo))
    return {"private": bool(d.get("private")), "default_branch": d.get("default_branch") or "main",
            "created_at": d.get("created_at", ""), "pushed_at": d.get("pushed_at", ""), "size_kb": d.get("size", 0),
            "fork": bool(d.get("fork")), "parent": (d.get("parent") or {}).get("full_name", ""), "language": d.get("language") or ""}


def commits(owner: str, repo: str, *, until: str = "", since: str = "", sha: str = "", max_commits: int = 300) -> list[dict]:
    """Newest first. until/since are ISO UTC ('2026-12-06T03:30:00Z')."""
    out, page = [], 1
    while len(out) < max_commits:
        params = {"per_page": 100, "page": page}
        if until:
            params["until"] = until
        if since:
            params["since"] = since
        if sha:
            params["sha"] = sha
        batch = request("GET", _r(owner, repo) + "/commits", params=params)
        if not batch:
            break
        for c in batch:
            commit = c.get("commit") or {}
            out.append({"sha": c.get("sha", ""), "author_login": (c.get("author") or {}).get("login", "") or "",
                        "author_email": (commit.get("author") or {}).get("email", ""),
                        "date": (commit.get("author") or {}).get("date", "") or (commit.get("committer") or {}).get("date", ""),
                        "message": (commit.get("message") or "")[:500]})
        if len(batch) < 100:
            break
        page += 1
    return out[:max_commits]


def commit_stats(owner: str, repo: str, sha: str) -> dict:
    d = request("GET", _r(owner, repo) + f"/commits/{quote(sha, safe='')}")
    stats = d.get("stats") or {}
    return {"additions": stats.get("additions", 0), "deletions": stats.get("deletions", 0), "files": len(d.get("files") or []),
            "paths": [f.get("filename", "") for f in (d.get("files") or [])][:200],
            "patch": "\n".join(f"--- {f.get('filename')}\n{(f.get('patch') or '')[:3000]}" for f in (d.get("files") or [])[:40])[:40000]}


def _tarball_path(owner: str, repo: str, sha: str) -> Path:
    safe = lambda x: "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in x.lower())[:80]
    return Path(os.getenv("ARBITER_UPLOADS", "uploads")) / "_code" / f"{safe(owner)}__{safe(repo)}__{safe(sha)}.tgz"


def tarball(owner: str, repo: str, ref: str) -> bytes:
    """The code at one commit. A commit never changes, so the download is kept on disk for the review and the deep review
    (two GitHub calls saved per team) and deleted when the event's reports are ready (engine.job_finish)."""
    exact = len(ref) == 40 and all(ch in "0123456789abcdef" for ch in ref.lower())
    path = _tarball_path(owner, repo, ref) if exact else None
    if path and path.is_file():
        return path.read_bytes()
    data = request("GET", _r(owner, repo) + f"/tarball/{quote(ref, safe='')}", raw=True)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident()}.part")
        tmp.write_bytes(data)
        tmp.replace(path)
    return data


def forget_tarball(sha: str) -> None:
    root = Path(os.getenv("ARBITER_UPLOADS", "uploads")) / "_code"
    for p in root.glob(f"*__{sha.lower()}.tgz") if root.is_dir() else []:
        p.unlink(missing_ok=True)


def code_download_url(owner: str, repo: str, ref: str) -> str:
    """For a private repository: GitHub's own short-lived download link (it expires in minutes), so the runner can fetch
    the code without us storing any token there. '' if GitHub gives none."""
    try:
        with httpx.Client(headers=_headers(), timeout=httpx.Timeout(30, connect=10), follow_redirects=False) as client:
            resp = client.get(API + _r(owner, repo) + f"/tarball/{quote(ref, safe='')}")
    except httpx.HTTPError:
        return ""
    return resp.headers.get("location", "") if resp.status_code in (301, 302, 307) else ""


# ---------------------------------------------------------------- checks on GitHub Actions (our own runner repository)
def runner_repo() -> str:
    return os.getenv("ARBITER_RUNNER_REPO", "").strip()            # e.g. "Samuel777822/arbiter-runner"


def dispatch_check(*, run_id: str, teams: list[dict]) -> None:
    """One GitHub run for several teams: teams = [{id, repo, sha, live, code}] (code: a private repository's short-lived link)."""
    owner_repo = runner_repo()
    inputs = {"run_id": run_id, "teams": json.dumps(teams, separators=(",", ":"))}
    request("POST", f"/repos/{owner_repo}/actions/workflows/arbiter-check.yml/dispatches", json={"ref": "main", "inputs": inputs})


_runs_cache = {"at": 0.0, "runs": []}
_runs_lock = threading.Lock()
RUNS_FRESH_S = 15


def _list_runs() -> list[dict]:
    """The runner's recent check runs, newest first: up to 300 (200 teams' checks can be in flight at once)."""
    owner_repo, runs = runner_repo(), []
    for page in (1, 2, 3):
        got = request("GET", f"/repos/{owner_repo}/actions/workflows/arbiter-check.yml/runs",
                      params={"per_page": 100, "page": page}).get("workflow_runs") or []
        runs += got
        if len(got) < 100:
            break
    return runs


def find_check(run_id: str) -> dict | None:
    """The workflow run named 'arbiter <run_id>': {id, status, conclusion} or None while GitHub hasn't started it.
    Every team's poll shares one list of runs, fetched at most every 15 seconds, instead of one GitHub call per team per poll."""
    def match(runs):
        for r in runs:
            if (r.get("name") or r.get("display_title") or "").endswith(run_id) or (r.get("display_title") or "").endswith(run_id):
                return {"id": r["id"], "status": r.get("status"), "conclusion": r.get("conclusion")}
        return None
    with _runs_lock:
        age = time.time() - _runs_cache["at"]
        found = match(_runs_cache["runs"]) if age <= RUNS_FRESH_S else None
        # refresh when the list is old, or when this check is missing from it (it may have started after the list was read)
        if age > RUNS_FRESH_S or (found is None and age > RUNS_FRESH_S / 5):
            _runs_cache["runs"], _runs_cache["at"] = _list_runs(), time.time()
            found = match(_runs_cache["runs"])
    return found


def delete_check_logs(gh_run_id: int) -> None:
    """Once the results are read, the run's log goes: it may show a private repository's short-lived download link."""
    try:
        request("DELETE", f"/repos/{runner_repo()}/actions/runs/{int(gh_run_id)}/logs")
    except GitHubError:
        pass


_artifacts: dict[int, tuple[float, bytes]] = {}


def check_artifact(gh_run_id: int) -> bytes | None:
    """The run's results (one zip for every team it checked). Kept 10 minutes, so the teams of one run download it once."""
    hit = _artifacts.get(gh_run_id)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    data = _check_artifact(gh_run_id)
    if data:
        for k in [k for k, v in _artifacts.items() if time.time() - v[0] >= 600]:
            _artifacts.pop(k, None)
        _artifacts[gh_run_id] = (time.time(), data)
    return data


def _check_artifact(gh_run_id: int) -> bytes | None:
    owner_repo = runner_repo()
    arts = request("GET", f"/repos/{owner_repo}/actions/runs/{gh_run_id}/artifacts").get("artifacts") or []
    art = next((a for a in arts if a.get("name", "").startswith("arbiter-") and not a.get("expired")), None)
    if not art:
        return None
    return request("GET", art["archive_download_url"], raw=True)


def wait_for_check(run_id: str, timeout: int = 900, poll: int = 10, sleep=time.sleep) -> tuple[dict | None, bytes | None]:
    waited = 0
    while waited < timeout:
        run = find_check(run_id)
        if run and run["status"] == "completed":
            return run, check_artifact(run["id"])
        sleep(poll)
        waited += poll
    return None, None
