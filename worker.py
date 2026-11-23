"""The worker: moves hackathons along and runs the engine's jobs. Production runs it as its own process (python worker.py);
run_local.py starts it inside the web app so one command is enough on a laptop.

Jobs run in parallel: ARBITER_WORKERS threads (default 10), each with its own database connection. engine.claim makes sure
two threads never take the same job; one thread also moves the clock (engine.tick) every 15 seconds. Most of a job is
waiting for GitHub or a model, so threads are the right tool: 10 of them do the work of 10 people waiting on the phone."""
import logging
import os
import threading
import time

from arbiter import engine
from arbiter.db import DB, init_db

log = logging.getLogger("arbiter.worker")
TICK_EVERY = 15.0


def workers() -> int:
    try:
        return max(1, int(os.getenv("ARBITER_WORKERS", "10")))
    except ValueError:
        return 10


def run_once() -> int:
    db = DB()
    try:
        engine.tick(db)
        return engine.run_due(db)
    finally:
        db.close()


def worker_thread(index: int, stop: threading.Event, idle: float = 2.0, ticks: bool = True) -> None:
    """One worker: take a due job, run it, repeat; rest a moment when nothing is due. Worker 0 also moves the clock."""
    db, last_tick = DB(), 0.0
    try:
        while not stop.is_set():
            try:
                if ticks and index == 0 and time.time() - last_tick >= TICK_EVERY:
                    last_tick = time.time()
                    engine.tick(db)
                if engine.run_one(db):
                    continue                                     # more may be waiting: go again at once
            except Exception:
                log.exception("worker %s round failed", index)
                try:
                    db.rollback()
                except Exception:
                    db.close()
                    db = DB()
            stop.wait(idle)
    finally:
        db.close()


def start_pool(n: int | None = None, stop: threading.Event | None = None, idle: float = 2.0, ticks: bool = True):
    stop = stop or threading.Event()
    threads = [threading.Thread(target=worker_thread, args=(i, stop, idle, ticks), name=f"arbiter-worker-{i}", daemon=True)
               for i in range(n or workers())]
    for t in threads:
        t.start()
    return stop, threads


def loop(stop: threading.Event | None = None, every: float = 2.0) -> None:
    stop, threads = start_pool(stop=stop, idle=every)
    for t in threads:
        t.join()


def start_in_background() -> threading.Thread:
    t = threading.Thread(target=loop, name="arbiter-worker", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    init_db()
    log.info("Arbiter worker: %s jobs at once", workers())
    loop()
