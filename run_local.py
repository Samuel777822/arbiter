"""Run Arbiter on this laptop: reads .env (if present), turns on the localhost-only test sign-in, serves http://localhost:8800."""
import os
from pathlib import Path

env = Path(__file__).with_name(".env")
if env.exists():
    for line in env.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())
os.environ.setdefault("ARBITER_DEV_LOGIN", "1")
if not os.getenv("ARBITER_GITHUB_TOKEN"):
    # On this laptop only: borrow the GitHub sign-in git already has, in memory, so no token is ever written to a file.
    import subprocess
    try:
        out = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n", capture_output=True,
                             text=True, timeout=15).stdout
        token = next((line[9:] for line in out.splitlines() if line.startswith("password=")), "")
        if token:
            os.environ["ARBITER_GITHUB_TOKEN"] = token
    except (OSError, subprocess.SubprocessError):
        pass
os.environ.setdefault("ARBITER_DB_PATH", str(Path(__file__).with_name("arbiter.db")))

from arbiter import create_app  # noqa: E402
from arbiter.db import init_db  # noqa: E402

os.environ.setdefault("ARBITER_AI_DEMO", "1")         # no AI key on the laptop: reports come from the facts, for free

init_db()
if os.getenv("ARBITER_INLINE_WORKER", "1") == "1":
    import worker
    worker.start_in_background()
app = create_app()
app.config["TEMPLATES_AUTO_RELOAD"] = True               # page changes show on refresh, without a restart
app.jinja_env.auto_reload = True
app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8800")))
