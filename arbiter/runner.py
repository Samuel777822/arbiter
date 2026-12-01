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
root = pathlib.Path("team"); out = pathlib.Path("out"); out.mkdir(exist_ok=True)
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
  const url = process.env.LIVE_URL, out = {url, ok: false, console_errors: [], failed_requests: [], views: []};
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
      await page.screenshot({path: `out/${name}.png`, fullPage: false});
      out.views.push(view); out.ok = out.ok || (view.status > 0 && view.status < 400);
    } catch (e) { out.views.push({name, error: String(e).slice(0, 300)}); }
    await ctx.close();
  }
  await browser.close();
  require("fs").writeFileSync("out/browser.json", JSON.stringify(out));
})();
'''

WORKFLOW = """# arbiter-check v3: managed by Arbiter. Runs one team's code on GitHub's machines. Read-only, no secrets.
name: arbiter check
run-name: arbiter ${{ inputs.run_id }}
on:
  workflow_dispatch:
    inputs:
      run_id: {description: "Arbiter run id", required: true}
      repo: {description: "Team repository URL", required: true}
      sha: {description: "Commit to check", required: true}
      live_url: {description: "Live site", required: false, default: ""}
      code_url: {description: "Private repositories only: GitHub's short-lived download link", required: false, default: ""}
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    env:
      REPO: ${{ inputs.repo }}
      SHA: ${{ inputs.sha }}
      LIVE_URL: ${{ inputs.live_url }}
    steps:
      - uses: actions/setup-node@v4
        with: {node-version: "20"}
      - uses: actions/setup-python@v5
        with: {python-version: "3.12"}
      - name: the team's code at the frozen commit
        continue-on-error: true
        env:
          CODE_URL: ${{ inputs.code_url }}
        run: |
          if [ -n "$CODE_URL" ]; then
            mkdir -p team && curl -sSfL "$CODE_URL" | tar -xz --strip-components=1 -C team
          else
            git clone --quiet --filter=blob:none "$REPO" team && cd team && git checkout --quiet "$SHA"
          fi
      - name: the live site in a real browser (runs while the code is built)
        if: ${{ inputs.live_url != '' }}
        continue-on-error: true
        run: |
          mkdir -p out shot && cd shot && npm init -y >/dev/null && npm install --silent --no-audit --no-fund playwright-core@1.49.1 >/dev/null
          cat > shot.js <<'JS'
""" + "\n".join("          " + line for line in SHOT_SCRIPT.strip().splitlines()) + """
          JS
          cd ..
          nohup setsid sh -c 'timeout 150 node shot/shot.js > out/shot.log 2>&1; touch out/shot.done' >/dev/null 2>&1 &
      - name: install, build and test
        continue-on-error: true
        run: |
          mkdir -p out
          cat > check.py <<'PY'
""" + "\n".join("          " + line for line in CHECK_SCRIPT.strip().splitlines()) + """
          PY
          python check.py
      - name: the browser's results
        if: ${{ inputs.live_url != '' }}
        continue-on-error: true
        run: |
          for i in $(seq 1 160); do [ -f out/shot.done ] && break; sleep 1; done
          tail -n 5 out/shot.log 2>/dev/null || true
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: arbiter-${{ inputs.run_id }}
          path: out/
          retention-days: 3
          if-no-files-found: ignore
"""


def read_artifact(zip_bytes: bytes) -> dict:
    """{'results': {...}, 'browser': {...}, 'screens': {'desktop': png bytes, 'mobile': png bytes}}"""
    out = {"results": {}, "browser": {}, "screens": {}}
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            names = set(z.namelist())
            if "results.json" in names:
                out["results"] = json.loads(z.read("results.json").decode("utf-8", "replace"))
            if "browser.json" in names:
                out["browser"] = json.loads(z.read("browser.json").decode("utf-8", "replace"))
            for view in ("desktop", "mobile"):
                if f"{view}.png" in names and z.getinfo(f"{view}.png").file_size < 4_000_000:
                    out["screens"][view] = z.read(f"{view}.png")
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
