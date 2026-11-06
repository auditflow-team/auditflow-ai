"""Real APScheduler with MOCK engine adapters only: no DB, web server or delivery."""

from datetime import datetime, timezone
import logging
from threading import Event, Thread

from apscheduler.events import EVENT_JOB_MAX_INSTANCES
import pytest

from app.scheduler.engine import TickResult
from app.scheduler.runner import MockReminderRunner, main


@pytest.fixture
def runner(monkeypatch):
    value = MockReminderRunner()
    # Use the real scheduler, paused so direct tick tests have no background races.
    original_start = value._scheduler.start
    monkeypatch.setattr(value._scheduler, "start", lambda: original_start(paused=True))
    yield value
    value.stop()


def test_lifecycle_and_unique_job_registration(runner):
    assert not runner._scheduler.running
    assert runner.tick() is None
    assert runner.start() is True
    assert runner.start() is False
    jobs = runner._scheduler.get_jobs()
    assert len(jobs) == 1
    assert jobs[0].id == runner.JOB_ID
    assert jobs[0].max_instances == 1 and jobs[0].coalesce is True
    assert runner.stop() is True
    assert runner.stop() is False
    assert not runner._scheduler.running
    assert runner.tick() is None
    with pytest.raises(RuntimeError, match="new instance"):
        runner.start()


def test_stop_before_start_is_safe(runner):
    assert runner.stop() is True
    assert runner.stop() is False


def test_start_failure_can_retry_without_duplicate_pending_jobs(runner, monkeypatch):
    paused_start = runner._scheduler.start
    monkeypatch.setattr(runner._scheduler, "start", lambda: (_ for _ in ()).throw(RuntimeError("start failure")))
    with pytest.raises(RuntimeError, match="start failure"):
        runner.start()
    assert runner.tick() is None
    monkeypatch.setattr(runner._scheduler, "start", paused_start)
    assert runner.start() is True
    assert len(runner._scheduler.get_jobs()) == 1


@pytest.mark.parametrize("interval", [0, -1, float("nan"), float("inf")])
def test_invalid_intervals_rejected(interval):
    with pytest.raises(ValueError, match="positive"):
        MockReminderRunner(interval_seconds=interval)


def test_overlapping_direct_ticks_are_skipped_and_lock_is_released(runner, monkeypatch):
    entered, release = Event(), Event()
    calls = []

    def slow_tick(now):
        calls.append(now)
        entered.set()
        assert release.wait(3)
        return TickResult()

    monkeypatch.setattr(runner.engine, "tick", slow_tick)
    runner.start()
    worker = Thread(target=runner.tick)
    worker.start()
    try:
        assert entered.wait(3)
        assert runner.tick() is None
        assert len(calls) == 1
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive()
    assert runner.tick() == TickResult()
    assert len(calls) == 2


def test_stop_waits_for_direct_active_tick(runner, monkeypatch):
    entered, release, shutting_down, stopped = Event(), Event(), Event(), Event()

    def slow_tick(_now):
        entered.set()
        assert release.wait(3)
        return TickResult()

    original_shutdown = runner._scheduler.shutdown

    def shutdown(*args, **kwargs):
        shutting_down.set()
        return original_shutdown(*args, **kwargs)

    monkeypatch.setattr(runner.engine, "tick", slow_tick)
    monkeypatch.setattr(runner._scheduler, "shutdown", shutdown)
    runner.start()
    worker = Thread(target=runner.tick)
    closer = Thread(target=lambda: (runner.stop(), stopped.set()))
    worker.start()
    try:
        assert entered.wait(3)
        closer.start()
        assert shutting_down.wait(3)
        assert not stopped.is_set()
    finally:
        release.set()
        worker.join(3)
        if closer.ident is not None:
            closer.join(3)
    assert stopped.is_set()
    assert not worker.is_alive() and not closer.is_alive()
    assert runner.tick() is None


def test_source_failure_does_not_kill_later_ticks(runner, monkeypatch, caplog):
    # Earlier DB tests call Alembic fileConfig(), which disables existing loggers.
    # Isolate this logging assertion and restore the previous state after the test.
    monkeypatch.setattr(logging.getLogger("app.scheduler.runner"), "disabled", False)
    caplog.set_level(logging.ERROR, logger="app.scheduler.runner")
    original = runner.source.upcoming
    calls = 0

    def flaky(now, horizon):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("source unavailable")
        return original(now, horizon)

    monkeypatch.setattr(runner.source, "upcoming", flaky)
    runner.start()
    assert runner.tick() is None
    assert "next tick may retry" in caplog.text
    assert len(runner.tick().sent) == 2
    assert len(runner.tick().already_sent) == 2
    assert len(runner.notifier.sent) == 2


def test_mock_notifier_failure_retries_without_resending_success(runner, monkeypatch):
    original = runner.notifier.send
    failed = False

    def flaky(reminder):
        nonlocal failed
        if not failed:
            failed = True
            raise ConnectionError("mock failure")
        original(reminder)

    monkeypatch.setattr(runner.notifier, "send", flaky)
    runner.start()
    first = runner.tick()
    assert len(first.failed) == 1 and len(first.sent) == 1
    second = runner.tick()
    assert len(second.sent) == 1 and len(second.already_sent) == 1
    assert len(runner.notifier.sent) == 2


def test_real_interval_scheduler_recovers_after_tick_exception(monkeypatch):
    runner = MockReminderRunner(interval_seconds=0.02)
    recovered = Event()
    calls = []

    def flaky(now):
        assert now.tzinfo is not None
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("mock tick failure")
        recovered.set()
        return TickResult()

    monkeypatch.setattr(runner.engine, "tick", flaky)
    try:
        runner.start()
        assert recovered.wait(3)
    finally:
        runner.stop()
    assert len(calls) >= 2
    count = len(calls)
    assert runner.tick() is None and len(calls) == count


def test_real_scheduler_skips_job_while_previous_tick_is_active(monkeypatch):
    runner = MockReminderRunner(interval_seconds=0.02)
    entered, release, skipped = Event(), Event(), Event()
    calls = []

    def slow_tick(now):
        calls.append(now)
        entered.set()
        assert release.wait(3)
        return TickResult()

    runner._scheduler.add_listener(lambda _event: skipped.set(), EVENT_JOB_MAX_INSTANCES)
    monkeypatch.setattr(runner.engine, "tick", slow_tick)
    try:
        runner.start()
        assert entered.wait(3)
        assert skipped.wait(3)
        assert len(calls) == 1
    finally:
        release.set()
        runner.stop()


def test_fresh_runner_has_no_durable_sent_history():
    first = MockReminderRunner()
    second = MockReminderRunner()
    try:
        key = ("MOCK-SLOT-1", 30, datetime.now(timezone.utc).isoformat())
        first.sent_log.add(key)
        assert not second.sent_log.contains(key)
    finally:
        first.stop()
        second.stop()


def test_cli_requires_explicit_mock_mode():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["--mode", "live"])
    assert exc.value.code == 2


def test_cli_stops_and_restores_signal_handlers(monkeypatch):
    import app.scheduler.runner as module

    real_runner = MockReminderRunner()
    calls = []
    handlers = {module.signal.SIGINT: "old-int", module.signal.SIGTERM: "old-term"}
    original_start = real_runner.start

    def fake_signal(signum, handler):
        previous = handlers[signum]
        handlers[signum] = handler
        return previous

    def start_then_interrupt():
        calls.append("start")
        original_start()
        handlers[module.signal.SIGINT](module.signal.SIGINT, None)

    monkeypatch.setattr(module.signal, "signal", fake_signal)
    monkeypatch.setattr(module, "MockReminderRunner", lambda **_kwargs: real_runner)
    monkeypatch.setattr(real_runner, "start", start_then_interrupt)
    assert main(["--mode", "mock"]) == 0
    assert calls == ["start"] and not real_runner._scheduler.running
    assert handlers == {module.signal.SIGINT: "old-int", module.signal.SIGTERM: "old-term"}
