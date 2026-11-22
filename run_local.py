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
os.environ.setdefault("ARBITER_DB_PATH", str(Path(__file__).with_name("arbiter.db")))

from arbiter import create_app  # noqa: E402
from arbiter.db import init_db  # noqa: E402

init_db()
create_app().run(host="127.0.0.1", port=int(os.getenv("PORT", "8800")))
