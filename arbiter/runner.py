"""The check that runs on GitHub's machines (never ours): clone the team's repository at the frozen commit, find its stack,
install / build / test it, and open the live site in a real browser (desktop + phone screenshots, console errors, failed
requests, page text). Results come back as an artifact (results.json + screenshots).

It lives in OUR runner repository (ARBITER_RUNNER_REPO), with read-only permissions and no secrets. Inputs reach the shell
only as environment variables, so a repository name can never become a command.

Set up once:  python -m arbiter.runner setup   (needs ARBITER_GITHUB_TOKEN with 'repo' + 'workflow' on the runner repo)"""
from __future__ import annotations

import base64
import io
import json
import zipfile

CHECK_SCRIPT = r'''
import json, os, subprocess, time, pathlib
root = pathlib.Path(os.environ.get("CHECK_ROOT", "team")); out = pathlib.Path(os.environ.get("CHECK_OUT", "out")); out.mkdir(parents=True, exist_ok=True)
steps, stacks = [], []
END = time.time() + 360                       # 1 Dec: install + build + test share 6 minutes in all, so a check never runs long
def run(stack, name, cmd, cwd, timeout=240):
    t = time.time()
    timeout = int(min(timeout, END - t))
    if timeout < 5:
        steps.append({"stack": stack, "name": name, "rc": 124, "seconds": 0, "tail": "skipped: the check's 6 minutes were used up"})
        return 124
    try:
        p = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=timeout, env={**os.environ, "CI": "true"})
        rc, log = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        rc, log = 124, f"timed out after {timeout}s"
    steps.append({"stack": stack, "name": name, "rc": rc, "seconds": round(time.time() - t), "tail": log[-4000:]})
    return rc
dirs = [root] + [d for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".") and d.name not in ("node_modules", "docs")] if root.exists() else []
for d in dirs:
    rel = str(d.relative_to(root)) or "."
    if (d / "package.json").exists():
        stacks.append({"stack": "node", "dir": rel})
        pkg = json.loads((d / "package.json").read_text(errors="replace") or "{}")
        scripts = pkg.get("scripts") or {}
        inst = "npx -y pnpm install --frozen-lockfile || npx -y pnpm install" if (d / "pnpm-lock.yaml").exists() else \
               "npx -y yarn install --frozen-lockfile || npx -y yarn install" if (d / "yarn.lock").exists() else \
               "npm ci --no-audit --no-fund || npm install --no-audit --no-fund"
        if run("node:" + rel, "install", inst, d) == 0:
            if "build" in scripts: run("node:" + rel, "build", "npm run build", d)
            if "test" in scripts and "no test specified" not in scripts["test"]: run("node:" + rel, "test", "npm test", d)
    if (d / "requirements.txt").exists() or (d / "pyproject.toml").exists():
        stacks.append({"stack": "python", "dir": rel})
        req = "pip install -r requirements.txt" if (d / "requirements.txt").exists() else "pip install ."
        run("python:" + rel, "install", req, d)
        run("python:" + rel, "build", "python -m compileall -q -x '(venv|node_modules)' .", d)
        if list(d.rglob("test_*.py")) or list(d.rglob("*_test.py")): run("python:" + rel, "test", "pip install pytest -q && python -m pytest -q --maxfail=30", d)
    if (d / "pom.xml").exists():
        stacks.append({"stack": "java", "dir": rel}); run("java:" + rel, "test", "mvn -q -B test", d, 600)
    elif (d / "build.gradle").exists() or (d / "build.gradle.kts").exists():
        stacks.append({"stack": "java", "dir": rel}); run("java:" + rel, "test", "chmod +x gradlew; ./gradlew test --no-daemon -q || gradle test -q", d, 600)
    if (d / "go.mod").exists():
        stacks.append({"stack": "go", "dir": rel}); run("go:" + rel, "build", "go build ./...", d); run("go:" + rel, "test", "go test ./...", d)
json.dump({"version": 1, "cloned": root.exists(), "stacks": stacks, "steps": steps}, open(out / "results.json", "w"))
print(json.dumps([(s["stack"], s["name"], s["rc"]) for s in steps]))
'''

SHOT_SCRIPT = r'''
const { chromium } = require("playwright-core");
(async () => {
  const url = process.env.LIVE_URL, dir = process.env.SHOT_OUT || "out", out = {url, ok: false, console_errors: [], failed_requests: [], views: []};
  // 1 Dec: GitHub's Ubuntu machines already have Google Chrome, so no browser is downloaded for each check
  let browser;
  try { browser = await chromium.launch({channel: "chrome"}); }
  catch (e) { browser = await chromium.launch({executablePath: process.env.CHROME_BIN || "/usr/bin/google-chrome"}); }
  for (const [name, w, h, mobile] of [["desktop", 1366, 860, false], ["mobile", 390, 844, true]]) {
    const ctx = await browser.newContext({viewport: {width: w, height: h}, isMobile: mobile, deviceScaleFactor: 1});
    const page = await ctx.newPage();
    page.on("console", m => { if (m.type() === "error" && out.console_errors.length < 30) out.console_errors.push(m.text().slice(0, 300)); });
    page.on("requestfailed", r => { if (out.failed_requests.length < 30) out.failed_requests.push(r.url().slice(0, 200)); });
    const t = Date.now();
    try {
      const resp = await page.goto(url, {waitUntil: "networkidle", timeout: 45000});
      await page.waitForTimeout(1500);
      const view = {name, status: resp ? resp.status() : 0, load_ms: Date.now() - t, title: await page.title(),
        sideways_scroll: await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2)};
      if (name === "desktop") { out.text = (await page.evaluate(() => document.body.innerText)).slice(0, 4000);
        out.links = await page.evaluate(() => [...document.querySelectorAll("a,button")].slice(0, 40).map(e => (e.innerText || "").trim().slice(0, 40)).filter(Boolean)); }
      await page.screenshot({path: `${dir}/${name}.png`, fullPage: false});
      out.views.push(view); out.ok = out.ok || (view.status > 0 && view.status < 400);
    } catch (e) { out.views.push({name, error: String(e).slice(0, 300)}); }
    await ctx.close();
  }
  await browser.close();
  require("fs").writeFileSync(`${dir}/browser.json`, JSON.stringify(out));
})();
'''

BATCH_SCRIPT = r'''
# 2 Dec: one GitHub run checks several teams side by side (GitHub Free runs 20 jobs at once, not 20 teams). Team data
# arrives only as JSON in an environment variable and reaches commands only as list arguments or environment variables:
# never through a shell, so a repository name can never become a command.
import json, os, pathlib, re, shutil, subprocess, sys, tarfile, tempfile, threading, time, urllib.request
teams = json.loads(os.environ.get("TEAMS_JSON") or "[]")
if not teams and os.environ.get("REPO"):          # the older one-team inputs: results at the top of the artifact
    teams = [{"id": "", "repo": os.environ["REPO"], "sha": os.environ.get("SHA", ""), "live": os.environ.get("LIVE_URL", ""),
              "code": os.environ.get("CODE_URL", "")}]
safe = [t for t in teams if re.fullmatch(r"[A-Za-z0-9-]{0,40}", t.get("id", ""))]
def dirs(t):
    base = pathlib.Path("t") / (t["id"] or "_one")
    return base / "team", pathlib.Path("out") / t["id"] if t["id"] else pathlib.Path("out")
def fetch(t):
    team, out = dirs(t); out.mkdir(parents=True, exist_ok=True); team.parent.mkdir(parents=True, exist_ok=True)
    try:
        if t.get("code"):                          # a private repository: GitHub's short-lived link, no token stored here
            with tempfile.NamedTemporaryFile(delete=False) as f, urllib.request.urlopen(t["code"], timeout=120) as r:
                shutil.copyfileobj(r, f)
            with tarfile.open(f.name, "r:gz") as tar:
                members = [m for m in tar.getmembers() if "/" in m.name and not m.name.startswith("/") and ".." not in m.name.split("/")]
                for m in members:
                    m.name = m.name.split("/", 1)[1]
                tar.extractall(team, members=[m for m in members if m.name], filter="data")
            os.unlink(f.name)                          # the private code's download is not left lying around
        else:
            subprocess.run(["git", "clone", "--quiet", "--filter=blob:none", t["repo"], str(team)], check=True, timeout=240)
            subprocess.run(["git", "checkout", "--quiet", t["sha"]], cwd=team, check=True, timeout=60)
    except Exception as e:
        print("could not fetch", t["id"] or "the team", type(e).__name__)
mode = sys.argv[1]
if mode == "fetch":
    for d in ("t", "out"):                          # the runner's own copies: no team user may even look inside
        pathlib.Path(d).mkdir(exist_ok=True); os.chmod(d, 0o700)
    threads = [threading.Thread(target=fetch, args=(t,)) for t in safe]
    [x.start() for x in threads]; [x.join() for x in threads]
elif mode == "browse":                             # each live site in its own background browser, while the code builds
    for t in safe:
        if t.get("live"):
            team, out = dirs(t)
            env = {**os.environ, "LIVE_URL": t["live"], "SHOT_OUT": str(out)}
            subprocess.Popen(["timeout", "150", "node", "shot/shot.js"], env=env, start_new_session=True,
                             stdout=open(out / "shot.log", "w"), stderr=subprocess.STDOUT)
elif mode == "check":                              # every team's install, build and test at the same time, each one walled off
    # 2 Dec (security review): teams compete, so one team's code (its install scripts and tests run here) must never see
    # or touch another team's code, links or results. Each team runs as its own Linux user without sudo, in a private
    # folder (700) under /srv/arb, with a clean environment (no team list, no private links). Results are collected by
    # the runner only after every team has finished and every team user's leftover process is stopped.
    def sudo(*args):
        subprocess.run(["sudo", "-n", *args], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # the runner's home holds GitHub's own copy of this run's inputs (event.json, with every team's private link), the
    # workspace and the temp folders: no team user may enter it at all
    sudo("chmod", "700", os.path.expanduser("~"))
    for d in (os.environ.get("RUNNER_TEMP", ""), os.path.dirname(os.environ.get("GITHUB_EVENT_PATH", ""))):
        if d:
            sudo("chmod", "700", d)
    sudo("mkdir", "-p", "/srv/arb"); sudo("chmod", "755", "/srv/arb")
    sudo("install", "-m", "644", "check.py", "/srv/arb/check.py")
    plain_path = ":".join(p for p in os.environ.get("PATH", "/usr/bin:/bin").split(":") if p)
    procs = []
    for i, t in enumerate(safe):
        team, out = dirs(t)
        user, home = f"arb{i}", f"/srv/arb/{i}"
        sudo("useradd", "--create-home", "--home-dir", f"/home/arb{i}", "--shell", "/bin/bash", user)
        for deny in ("/etc/cron.deny", "/etc/at.deny"):         # no scheduled jobs that outlive the check
            subprocess.run(["sudo", "-n", "tee", "-a", deny], input=user + chr(10), text=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False)
        sudo("mkdir", "-p", f"{home}/team", f"{home}/out", f"{home}/tmp")
        if team.exists():
            sudo("cp", "-a", f"{team}/.", f"{home}/team/")
        for sub_dir in ("team", "out", "tmp"):                   # the team owns what is inside its folders...
            sudo("chown", "-R", f"{user}:{user}", f"{home}/{sub_dir}"); sudo("chmod", "700", f"{home}/{sub_dir}")
        sudo("chown", f"root:{user}", home); sudo("chmod", "750", home)   # ...but can't swap the folders themselves
        clean = ["env", "-i", f"PATH={plain_path}", f"HOME=/home/{user}", "CI=true", "LANG=C.UTF-8", f"TMPDIR={home}/tmp",
                 f"CHECK_ROOT={home}/team", f"CHECK_OUT={home}/out", f"PYBIN={sys.executable}",
                 "sh", "-c", 'umask 077; exec "$PYBIN" /srv/arb/check.py']          # a fixed command: no team data in it
        procs.append(subprocess.Popen(["sudo", "-n", "-u", user, "-H", *clean]))
    for proc in procs:
        proc.wait()
    for i, t in enumerate(safe):                     # stop everything a team left running, until nothing is left
        for _ in range(20):
            sudo("pkill", "-KILL", "-u", f"arb{i}")
            if subprocess.run(["pgrep", "-u", f"arb{i}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
                break
            time.sleep(0.2)
    for i, t in enumerate(safe):
        team, out = dirs(t)
        out.mkdir(parents=True, exist_ok=True)
        src = f"/srv/arb/{i}/out/results.json"
        # read AS THE TEAM'S OWN USER, never as root: whatever it planted (a link, a swapped file), it can only ever get
        # what that team could already read; then only if small and valid JSON
        # only a regular file (a pipe would block the read, a link is never followed), and never more than 10 seconds
        try:
            data = subprocess.run(["sudo", "-n", "-u", f"arb{i}", "sh", "-c",
                                   'test -f "$1" && test ! -L "$1" && exec head -c 2097153 -- "$1"', "_", src],
                                  capture_output=True, timeout=10).stdout
        except subprocess.TimeoutExpired:
            data = b""
        if 0 < len(data) <= 2097152:
            try:
                json.loads(data)
                (out / "results.json").write_bytes(data)
            except ValueError:
                pass
elif mode == "wait":                               # the browsers: done, or out of time
    end = time.time() + 160
    while time.time() < end and any(t.get("live") and not (dirs(t)[1] / "browser.json").exists() for t in safe):
        time.sleep(1)
'''

WORKFLOW = """# arbiter-check v4: managed by Arbiter. Checks up to a few teams' code side by side on GitHub's machines. Read-only, no secrets.
name: arbiter check
run-name: arbiter ${{ inputs.run_id }}
on:
  workflow_dispatch:
    inputs:
      run_id: {description: "Arbiter run id", required: true}
      teams: {description: "The teams, as JSON: [{id, repo, sha, live, code}] (code: a private repository's short-lived link)", required: false, default: ""}
      repo: {description: "One team (older form): repository URL", required: false, default: ""}
      sha: {description: "One team (older form): commit to check", required: false, default: ""}
      live_url: {description: "One team (older form): live site", required: false, default: ""}
      code_url: {description: "One team (older form), private repositories only: GitHub's short-lived download link", required: false, default: ""}
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/setup-node@v4
        with: {node-version: "20"}
      - uses: actions/setup-python@v5
        with: {python-version: "3.12"}
      - name: the teams' code at their frozen commits
        continue-on-error: true
        env:
          TEAMS_JSON: ${{ inputs.teams }}
          REPO: ${{ inputs.repo }}
          SHA: ${{ inputs.sha }}
          LIVE_URL: ${{ inputs.live_url }}
          CODE_URL: ${{ inputs.code_url }}
        run: |
          cat > batch.py <<'PY'
""" + "\n".join("          " + line for line in BATCH_SCRIPT.strip().splitlines()) + """
          PY
          cat > check.py <<'PY'
""" + "\n".join("          " + line for line in CHECK_SCRIPT.strip().splitlines()) + """
          PY
          python batch.py fetch
      - name: the live sites in a real browser (run while the code is built)
        continue-on-error: true
        env:
          TEAMS_JSON: ${{ inputs.teams }}
          REPO: ${{ inputs.repo }}
          LIVE_URL: ${{ inputs.live_url }}
        run: |
          mkdir -p shot && cd shot && npm init -y >/dev/null && npm install --silent --no-audit --no-fund playwright-core@1.49.1 >/dev/null
          cat > shot.js <<'JS'
""" + "\n".join("          " + line for line in SHOT_SCRIPT.strip().splitlines()) + """
          JS
          cd .. && python batch.py browse
      - name: install, build and test (every team at once)
        continue-on-error: true
        env:
          TEAMS_JSON: ${{ inputs.teams }}
          REPO: ${{ inputs.repo }}
        run: python batch.py check
      - name: the browsers' results
        continue-on-error: true
        env:
          TEAMS_JSON: ${{ inputs.teams }}
          REPO: ${{ inputs.repo }}
          LIVE_URL: ${{ inputs.live_url }}
        run: python batch.py wait
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: arbiter-${{ inputs.run_id }}
          path: out/
          retention-days: 3
          if-no-files-found: ignore
"""


def read_artifact(zip_bytes: bytes, team: str = "") -> dict:
    """{'results': {...}, 'browser': {...}, 'screens': {'desktop': png bytes, 'mobile': png bytes}} for one team. A shared run
    keeps each team in its own folder (team = its id); a one-team run, or an older one, keeps it at the top."""
    out = {"results": {}, "browser": {}, "screens": {}}
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            names = set(z.namelist())
            pre = f"{team}/" if team else ""           # a named team: only its own folder, never anything at the top
            if pre + "results.json" in names:
                out["results"] = json.loads(z.read(pre + "results.json").decode("utf-8", "replace"))
            if pre + "browser.json" in names:
                out["browser"] = json.loads(z.read(pre + "browser.json").decode("utf-8", "replace"))
            for view in ("desktop", "mobile"):
                if f"{pre}{view}.png" in names and z.getinfo(f"{pre}{view}.png").file_size < 4_000_000:
                    out["screens"][view] = z.read(f"{pre}{view}.png")
    except (zipfile.BadZipFile, ValueError, KeyError):
        pass
    return out


def summarize_build(results: dict) -> dict:
    """Plain facts for the report: passed / failed / not run, per stack, without judging lint."""
    steps = results.get("steps") or []
    gating = [s for s in steps if s["name"] in ("install", "build", "test")]
    tests = [s for s in steps if s["name"] == "test"]
    return {"ran": bool(gating), "cloned": bool(results.get("cloned", gating)), "stacks": results.get("stacks") or [],
            "passed": bool(gating) and all(s["rc"] == 0 for s in gating), "tests_ran": bool(tests),
            "tests_passed": bool(tests) and all(s["rc"] == 0 for s in tests),
            "steps": [{"stack": s["stack"], "name": s["name"], "ok": s["rc"] == 0, "seconds": s.get("seconds", 0),
                       "tail": (s.get("tail") or "")[-1500:]} for s in steps]}


def setup_runner() -> str:
    """Create or update the workflow in the runner repository."""
    from . import github
    repo = github.runner_repo()
    if not repo:
        raise SystemExit("Set ARBITER_RUNNER_REPO (e.g. you/arbiter-runner) and ARBITER_GITHUB_TOKEN first.")
    path = f"/repos/{repo}/contents/.github/workflows/arbiter-check.yml"
    body = {"message": "Arbiter check workflow", "content": base64.b64encode(WORKFLOW.encode()).decode(), "branch": "main"}
    try:
        body["sha"] = github.request("GET", path, params={"ref": "main"})["sha"]
    except github.GitHubError as exc:
        if exc.status != 404:
            raise
    github.request("PUT", path, json=body)
    return f"Workflow installed in {repo}"


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["setup"]:
        print(setup_runner())
