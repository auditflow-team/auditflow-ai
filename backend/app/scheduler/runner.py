"""Reminder runners: standalone MOCK runner and PostgreSQL runner. No web app registration or escalation.

Both share one APScheduler lifecycle (``_IntervalReminderRunner``); only the tick body differs.
- ``--mode mock``: in-memory fixture slots, recording notifier, in-memory sent log.
- ``--mode db``: real ``schedule_slots`` via ``app.scheduler.db.run_db_tick`` (DATABASE_URL), records
  ``NOTIFICATION_SENT`` in the Audit Trail, cross-process exclusion by PostgreSQL advisory lock.
"""

import argparse
from collections.abc import Callable
from datetime import datetime, timezone
import logging
import math
import signal
from threading import Event, Lock

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import Engine

from app.scheduler.engine import InMemorySentLog, ReminderEngine, TickResult
from app.scheduler.mock import MockScheduleSource, RecordingNotifier, demo_slots

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class _IntervalReminderRunner:
    """One-shot lifecycle: repeated start/stop is safe; create a new runner after stop.

    Locks and max_instances protect this instance only. Cross-process exclusion is the DB runner's advisory lock.
    APScheduler job state is in memory.
    """

    JOB_ID = "reminder-tick"
    LABEL = "reminder"

    def __init__(self, *, interval_seconds: float = 60, clock: Callable[[], datetime] = utc_now):
        if not math.isfinite(interval_seconds) or interval_seconds <= 0:
            raise ValueError("interval_seconds must be finite and positive")
        self.clock = clock
        self.interval_seconds = interval_seconds
        self._scheduler = BackgroundScheduler(
            timezone=timezone.utc,
            jobstores={"default": MemoryJobStore()},
            executors={"default": ThreadPoolExecutor(max_workers=1)},
        )
        self._lifecycle_lock = Lock()
        self._tick_lock = Lock()
        self._running = Event()
        self._closed = False

    def _run_tick(self) -> TickResult | None:
        raise NotImplementedError

    def start(self) -> bool:
        """Register one interval job and start. Return False when already running."""
        with self._lifecycle_lock:
            if self._closed:
                raise RuntimeError("Runner has stopped; create a new instance")
            if self._running.is_set():
                return False
            self._scheduler.add_job(
                self.tick, "interval", seconds=self.interval_seconds, id=self.JOB_ID,
                replace_existing=True, max_instances=1, coalesce=True,
                misfire_grace_time=60, next_run_time=self.clock(),
            )
            self._running.set()
            try:
                self._scheduler.start()
            except Exception:
                self._running.clear()
                raise
            return True

    def tick(self) -> TickResult | None:
        """Skip overlap; contain a failed tick so a later scheduled tick can recover."""
        if not self._running.is_set() or not self._tick_lock.acquire(blocking=False):
            return None
        try:
            if not self._running.is_set():
                return None
            result = self._run_tick()
            if result is not None:
                logger.info("%s tick: sent=%d already_sent=%d superseded=%d failed=%d", self.LABEL,
                            len(result.sent), len(result.already_sent), len(result.superseded), len(result.failed))
            return result
        except Exception:
            logger.exception("%s reminder tick failed; next tick may retry", self.LABEL)
            return None
        finally:
            self._tick_lock.release()

    def stop(self) -> bool:
        """Stop scheduling and wait for active work. Call from the controlling thread."""
        with self._lifecycle_lock:
            if self._closed:
                return False
            self._running.clear()
            self._closed = True
            if self._scheduler.running:
                self._scheduler.shutdown(wait=True)
            # Also wait for a direct tick invocation, outside APScheduler's executor.
            with self._tick_lock:
                pass
            return True


class MockReminderRunner(_IntervalReminderRunner):
    """MOCK: fixture slots, recording notifier and sent keys are in memory and lost on restart."""

    JOB_ID = "mock-reminder-tick"
    LABEL = "MOCK"

    def __init__(self, *, interval_seconds: float = 60, clock: Callable[[], datetime] = utc_now):
        super().__init__(interval_seconds=interval_seconds, clock=clock)
        self.source = MockScheduleSource(demo_slots(clock()))
        self.notifier = RecordingNotifier()
        self.sent_log = InMemorySentLog()
        self.engine = ReminderEngine(self.source, self.notifier, self.sent_log)

    def _run_tick(self) -> TickResult | None:
        return self.engine.tick(self.clock())


class DbReminderRunner(_IntervalReminderRunner):
    """Real ``schedule_slots`` → ``NOTIFICATION_SENT``. Returns None from tick when another runner holds the lock."""

    JOB_ID = "db-reminder-tick"
    LABEL = "DB"

    def __init__(self, db_engine: Engine, *, interval_seconds: float = 60, clock: Callable[[], datetime] = utc_now):
        super().__init__(interval_seconds=interval_seconds, clock=clock)
        self.db_engine = db_engine

    def _run_tick(self) -> TickResult | None:
        from app.scheduler.db import run_db_tick

        return run_db_tick(self.db_engine, self.clock())


def _build_runner(mode: str, interval_seconds: float) -> _IntervalReminderRunner:
    if mode == "db":
        from app.db.session import get_engine

        return DbReminderRunner(get_engine(), interval_seconds=interval_seconds)
    return MockReminderRunner(interval_seconds=interval_seconds)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T-30/T-10 reminder runner (mock: in memory; db: DATABASE_URL)")
    parser.add_argument("--mode", choices=["mock", "db"], required=True)
    parser.add_argument("--interval-seconds", type=float, default=60)
    args = parser.parse_args(argv)
    if not math.isfinite(args.interval_seconds) or args.interval_seconds <= 0:
        parser.error("--interval-seconds must be finite and positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    runner = _build_runner(args.mode, args.interval_seconds)
    stopped = Event()
    previous = {}
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, lambda *_: stopped.set())
        if args.mode == "mock":
            logger.warning("MOCK ONLY: no DB, actual delivery, Audit Trail or escalation; single process only")
        else:
            logger.warning("DB mode: in-app NOTIFICATION_SENT only (no mail/chat), no escalation; "
                           "runners are serialized by a PostgreSQL advisory lock")
        runner.start()
        stopped.wait()
    finally:
        runner.stop()
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
