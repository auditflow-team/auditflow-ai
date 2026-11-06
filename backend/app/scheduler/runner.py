"""Standalone MOCK runner. No DB, web app registration, real delivery or escalation."""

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

from app.scheduler.engine import InMemorySentLog, ReminderEngine, TickResult
from app.scheduler.mock import MockScheduleSource, RecordingNotifier, demo_slots

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MockReminderRunner:
    """One-shot lifecycle: repeated start/stop is safe; create a new runner after stop.

    Locks and max_instances protect this instance only, not separate processes/runners.
    The scheduler and sent log are deliberately in memory.
    """

    JOB_ID = "mock-reminder-tick"

    def __init__(self, *, interval_seconds: float = 60, clock: Callable[[], datetime] = utc_now):
        if not math.isfinite(interval_seconds) or interval_seconds <= 0:
            raise ValueError("interval_seconds must be finite and positive")
        self.clock = clock
        self.interval_seconds = interval_seconds
        self.source = MockScheduleSource(demo_slots(clock()))
        self.notifier = RecordingNotifier()
        self.sent_log = InMemorySentLog()
        self.engine = ReminderEngine(self.source, self.notifier, self.sent_log)
        self._scheduler = BackgroundScheduler(
            timezone=timezone.utc,
            jobstores={"default": MemoryJobStore()},
            executors={"default": ThreadPoolExecutor(max_workers=1)},
        )
        self._lifecycle_lock = Lock()
        self._tick_lock = Lock()
        self._running = Event()
        self._closed = False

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
            result = self.engine.tick(self.clock())
            logger.info("MOCK tick: sent=%d already_sent=%d superseded=%d failed=%d",
                        len(result.sent), len(result.already_sent), len(result.superseded), len(result.failed))
            return result
        except Exception:
            logger.exception("MOCK reminder tick failed; next tick may retry")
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MOCK T-30/T-10 runner; no real notifications")
    parser.add_argument("--mode", choices=["mock"], required=True)
    parser.add_argument("--interval-seconds", type=float, default=60)
    args = parser.parse_args(argv)
    if not math.isfinite(args.interval_seconds) or args.interval_seconds <= 0:
        parser.error("--interval-seconds must be finite and positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    runner = MockReminderRunner(interval_seconds=args.interval_seconds)
    stopped = Event()
    previous = {}
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, lambda *_: stopped.set())
        logger.warning("MOCK ONLY: no DB, actual delivery, Audit Trail or escalation; single process only")
        runner.start()
        stopped.wait()
    finally:
        runner.stop()
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
