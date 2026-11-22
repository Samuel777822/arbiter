"""The worker: moves hackathons along and runs the engine's jobs. Production runs it as its own process (python worker.py);
run_local.py starts it inside the web app so one command is enough on a laptop."""
import logging
import os
import threading
import time

from arbiter import engine
from arbiter.db import DB, init_db

log = logging.getLogger("arbiter.worker")


def run_once() -> int:
    db = DB()
    try:
        engine.tick(db)
        return engine.run_due(db)
    finally:
        db.close()


def loop(stop: threading.Event | None = None, every: float = 15.0) -> None:
    while not (stop and stop.is_set()):
        try:
            if run_once():
                continue                                     # more may be waiting: go again at once
        except Exception:
            log.exception("worker round failed")
        time.sleep(every)


def start_in_background() -> threading.Thread:
    t = threading.Thread(target=loop, name="arbiter-worker", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    init_db()
    loop()
