"""The worker: moves hackathons along and runs the engine's jobs. Production runs it as its own process (python worker.py);
run_local.py starts it inside the web app so one command is enough on a laptop.

Jobs run in parallel: ARBITER_WORKERS threads (default 20), each with its own database connection. engine.claim makes sure
two threads never take the same job; one thread also moves the clock (engine.tick) every 15 seconds. Most of a job is
waiting for GitHub or a model, so threads are the right tool: 20 of them do the work of 20 people waiting on the phone.

Resting (27 Nov, for the free database): when there is nothing to do (no jobs, no hackathon running or starting within
35 minutes) the workers stop asking the database every 2 seconds. Worker 0 looks once every ARBITER_REST_MIN minutes
(default 30), or at once when a form is sent in the same process. That lets Neon's free database sleep between uses
(its free plan has 100 compute-hours a month; asking every 2 seconds would keep it awake all month)."""
import logging
import os
import threading
import time

from arbiter import engine
from arbiter.db import DB, init_db

log = logging.getLogger("arbiter.worker")
TICK_EVERY = 15.0
BUSY_FOR = 120.0                     # after any sign of work, stay awake this many seconds


def rest_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("ARBITER_REST_MIN", "30")) * 60)
    except ValueError:
        return 1800.0


class Pace:
    """Shared by the threads of one pool: until when they keep asking for jobs every few seconds."""

    def __init__(self, resting: bool):
        self.resting = resting
        self.busy_until = time.time() + BUSY_FOR             # awake at start: finish what was left before a restart

    def awake(self) -> bool:
        return not self.resting or time.time() < self.busy_until

    def stay_awake(self) -> None:
        self.busy_until = time.time() + BUSY_FOR


def workers() -> int:
    try:
        return max(1, int(os.getenv("ARBITER_WORKERS", "20")))
    except ValueError:
        return 20


def run_once() -> int:
    db = DB(kind="engine")
    try:
        engine.tick(db)
        return engine.run_due(db)
    finally:
        db.close()


def worker_thread(index: int, stop: threading.Event, idle: float = 2.0, ticks: bool = True, pace: Pace | None = None) -> None:
    """One worker: take a due job, run it, repeat; rest a moment when nothing is due. Worker 0 also moves the clock.
    With a resting pace, the workers stop asking the database while there is nothing to do (see the top of this file).
    11 Dec (audit BUG-008): a worker borrows a connection from the engine's pool for one round (a job, or a look for one)
    and gives it back, instead of holding one for its whole life: 20 resting workers hold no connection at all."""
    pace = pace or Pace(resting=False)
    last_tick = 0.0
    while not stop.is_set():
        db = None
        try:
            if not pace.awake():
                if index != 0:
                    stop.wait(idle)                          # no database calls while resting
                    continue
                woken = engine.WAKE.wait(idle)               # worker 0: a form was sent, or 30 minutes passed
                if not woken and time.time() - last_tick < rest_seconds():
                    continue
                engine.WAKE.clear()
                db = DB(kind="engine")
                engine.tick(db)
                last_tick = time.time()
                if engine.has_work(db):
                    pace.stay_awake()
                db.commit()
                continue
            if engine.WAKE.is_set():
                engine.WAKE.clear()
                pace.stay_awake()
            db = DB(kind="engine")
            if ticks and index == 0 and time.time() - last_tick >= TICK_EVERY:
                last_tick = time.time()
                engine.tick(db)
                if pace.resting and engine.has_work(db):
                    pace.stay_awake()
                db.commit()
            if engine.run_one(db):
                pace.stay_awake()
                db.close()
                db = None
                continue                                     # more may be waiting: go again at once
            db.rollback()                                    # never sit "in a transaction" while waiting
        except Exception:
            log.exception("worker %s round failed", index)
            if db is not None:
                try:
                    db.rollback()
                except Exception:
                    pass
        finally:
            if db is not None:
                db.close()                                   # back to the engine's pool
        stop.wait(idle)


def start_pool(n: int | None = None, stop: threading.Event | None = None, idle: float = 2.0, ticks: bool = True,
               resting: bool = False):
    stop = stop or threading.Event()
    pace = Pace(resting)
    threads = [threading.Thread(target=worker_thread, args=(i, stop, idle, ticks, pace), name=f"arbiter-worker-{i}", daemon=True)
               for i in range(n or workers())]
    for t in threads:
        t.start()
    return stop, threads


def loop(stop: threading.Event | None = None, every: float = 2.0) -> None:
    stop, threads = start_pool(stop=stop, idle=every, resting=rest_seconds() > 0)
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
