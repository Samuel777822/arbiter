"""A fake GitHub at the HTTP level (it replaces github.request), so every real GitHub call Arbiter makes is counted, and a
fake model transport. Both can wait like the real services (seconds scaled down), and the fake GitHub Actions runs at most
20 checks at once, like GitHub's plan. Used by the tests and by scale_demo.py (200 teams)."""
from __future__ import annotations

import heapq
import io
import json
import re
import tarfile
import threading
import time
import zipfile

from arbiter import github

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
CODE = {"package.json": json.dumps({"dependencies": {"react": "18", "express": "4"}, "scripts": {"build": "vite build"}}),
        "src/App.jsx": "export default function App(){ return <main>Leaf doctor</main> }",
        "server/api.js": "const express = require('express');\nmodule.exports = express();",
        "README.md": "# A hackathon project\nIt does useful things."}


def _tarball() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, text in CODE.items():
            data = text.encode()
            info = tarfile.TarInfo("team-repo-abc/" + path)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _artifact(teams=("",)) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
      for team in teams:
        pre = f"{team}/" if team else ""
        z.writestr(pre + "results.json", json.dumps({"cloned": True, "stacks": [{"stack": "node", "dir": "."}], "steps": [
            {"stack": "node:.", "name": "install", "rc": 0, "seconds": 20, "tail": ""},
            {"stack": "node:.", "name": "build", "rc": 0, "seconds": 9, "tail": ""},
            {"stack": "node:.", "name": "test", "rc": 0, "seconds": 4, "tail": ""}]}))
        z.writestr(pre + "browser.json", json.dumps({"url": "https://x.app", "ok": True, "views": [{"name": "desktop", "status": 200}], "text": "Hi"}))
        z.writestr(pre + "desktop.png", PNG)
        z.writestr(pre + "mobile.png", PNG)
    return buf.getvalue()


class FakeGitHubHTTP:
    """Answers github.request(method, url, ...) like api.github.com. waits = seconds per call kind (already scaled);
    check_s = how long one check runs on GitHub Actions; at_once = how many checks GitHub runs at the same time."""

    def __init__(self, waits: dict | None = None, check_s: float = 0.0, at_once: int = 20,
                 dates=("2026-12-06T02:00:00Z", "2026-12-05T12:00:00Z", "2026-12-05T09:30:00Z")):
        self.waits, self.check_s, self.at_once, self.dates = waits or {}, check_s, at_once, dates
        self.calls: list[tuple[str, str]] = []
        self.dispatched: list[tuple[float, str]] = []
        self.teams_sent: list[str] = []                     # 2 Dec: one run can check several teams
        self.lock = threading.Lock()
        self.tar, self.zip = _tarball(), _artifact()
        self.start = "2026-12-05T09:30:00Z"

    def install(self, monkeypatch=None):
        if monkeypatch:
            monkeypatch.setattr(github, "request", self)
            monkeypatch.setattr(github, "runner_repo", lambda: "arbiter/runner")
            monkeypatch.setattr(github, "code_download_url", lambda o, r, s: "")
        else:
            github.request, github.runner_repo = self, (lambda: "arbiter/runner")
        github._runs_cache.update(at=0.0, runs=[])
        return self

    def _wait(self, kind):
        if self.waits.get(kind):
            time.sleep(self.waits[kind])

    def _runs(self):
        """Every dispatched check with its state now: GitHub starts at most `at_once` at a time, each takes check_s."""
        now, out, running = time.time(), [], []
        for i, (at, run_id) in enumerate(sorted(self.dispatched)):
            start = at
            if len(running) >= self.at_once:
                start = max(start, heapq.heappop(running))
            end = start + self.check_s
            heapq.heappush(running, end)
            status = "completed" if now >= end else ("in_progress" if now >= start else "queued")
            out.append({"id": i + 1, "name": f"arbiter {run_id}", "display_title": f"arbiter {run_id}", "status": status,
                        "conclusion": "success" if status == "completed" else None})
        return list(reversed(out))                                       # newest first, like GitHub

    def __call__(self, method, url, *, params=None, json=None, raw=False):
        path = url.replace(github.API, "")
        with self.lock:
            self.calls.append((method, path))
        github._count(method)
        if method == "POST" and path.endswith("/dispatches"):
            self._wait("dispatch")
            with self.lock:
                self.dispatched.append((time.time(), json["inputs"]["run_id"]))
                import json as _json
                self.teams_sent += [t["id"] for t in _json.loads(json["inputs"].get("teams") or "[]")] or [json["inputs"]["run_id"]]
            return {}
        if method == "DELETE":
            return {}
        if "/actions/workflows/" in path and path.endswith("/runs"):
            self._wait("list")
            with self.lock:
                runs = self._runs()
            page, per = int((params or {}).get("page", 1)), int((params or {}).get("per_page", 30))
            return {"workflow_runs": runs[(page - 1) * per: page * per]}
        m = re.search(r"/actions/runs/(\d+)/artifacts$", path)
        if m:
            return {"artifacts": [{"name": "arbiter-x", "expired": False, "archive_download_url": f"{github.API}/zip/{m.group(1)}"}]}
        if path.startswith("/zip/"):
            self._wait("artifact")
            with self.lock:
                return _artifact(tuple(self.teams_sent) + ("",))
        if "/tarball/" in path:
            self._wait("tarball")
            return self.tar
        m = re.search(r"^/repos/([^/]+)/([^/]+)/commits/([0-9a-f]+)$", path)
        if m:
            self._wait("stats")
            return {"stats": {"additions": 120, "deletions": 3}, "files": [{"filename": "src/App.jsx", "patch": "+ code"}]}
        if re.search(r"^/repos/[^/]+/[^/]+/commits$", path):
            self._wait("commits")
            until, since = (params or {}).get("until", ""), (params or {}).get("since", "")
            items = list(zip(("c3" * 20, "c2" * 20, "c1" * 20), self.dates))
            return [{"sha": sha, "author": {"login": "dev"}, "commit": {"author": {"email": "", "date": d}, "message": "work"}}
                    for sha, d in items if (not until or d <= until) and (not since or d > since)]
        if re.search(r"^/repos/[^/]+/[^/]+$", path):
            self._wait("info")
            return {"private": False, "default_branch": "main", "created_at": "2026-12-05T09:10:00Z", "size": 50, "fork": False}
        raise github.GitHubError("Repository or commit not found", 404)


class SlowModels:
    """A model transport that answers like the real models (by the job in the system prompt) after waiting `waits[step]`."""

    def __init__(self, waits: dict | None = None):
        self.waits, self.calls, self.lock = waits or {}, 0, threading.Lock()

    def __call__(self, model, messages, max_tokens, json_mode):
        system, user = messages[0]["content"], messages[1]["content"]
        text = "".join(p.get("text", "") for p in user) if isinstance(user, list) else user
        with self.lock:
            self.calls += 1
        if "screenshots of one team's LIVE site" in system:
            kind, data = "vision", {"loads": True, "first_impression": "Clean.", "looks_finished": "yes", "what_is_visible": "A page.",
                                    "matches_project": "yes", "problems": [], "mobile_ok": "yes", "notes_for_judges": "Works."}
        elif "rank these teams from best to worst" in system:
            cards = json.loads(text.split("<team_data>")[1].split("</team_data>")[0])
            kind, data = "rank", {"ranking": [{"team": c["team"], "score": c["score"], "reason": "Solid."}
                                              for c in sorted(cards, key=lambda c: -c["score"])]}
        else:
            name = text.split("Project: ")[1].split(" ")[0] if "Project: " in text else "P0"
            n = int(re.sub(r"\D", "", name) or 0)
            score = 3 + (n * 7) % 7
            kind = "deep" if "first_report" in text else "review"
            data = {"plain_summary": f"{name} works.", "questions": ["a", "b", "c"],
                    "brief": {"what_it_is": [f"{name}."], "what_works": ["It opens."], "what_doesnt": ["No tests."]},
                    "how_it_works": ["Opens it"], "architecture": {"components": [], "links": []}, "checks": [], "claims": [],
                    "criteria": [{"name": c, "score": score, "reason": "r"} for c in
                                 ("It works", "Fits the brief", "Technical quality", "Originality", "Completeness and polish", "Presentation")],
                    "flags": [], "strengths": [], "weaknesses": [], "confidence": "medium", "confidence_note": ""}
            if kind == "deep":
                data["judge_brief"] = {"what_it_is": ["x"], "what_works": ["y"], "what_doesnt": ["z"], "ask_them": ["q"]}
        if self.waits.get(kind):
            time.sleep(self.waits[kind])
        return {"text": json.dumps(data), "finish": "stop", "tokens_in": 20_000, "tokens_out": 1_500, "cached": 0, "cost_usd": None}
