"""T-30 / T-10 reminder engine (pure logic, MOCK source/notifier; no DB, no APScheduler)."""

from datetime import datetime, timedelta, timezone
import uuid

import pytest

from app.scheduler.engine import (InMemorySentLog, ReminderEngine, ScheduledSlot, SlotStatus, due_reminders)
from app.scheduler.mock import MockScheduleSource, RecordingNotifier, demo_slots

T0 = datetime(2026, 11, 9, 10, 0, tzinfo=timezone.utc)  # slot start used in most tests


def slot(starts_at=T0, status=SlotStatus.SCHEDULED, slot_id="S1"):
    return ScheduledSlot(slot_id, uuid.uuid5(uuid.NAMESPACE_URL, slot_id), starts_at, status, ("R1",))


def engine(*slots, notifier=None, log=None):
    n = notifier or RecordingNotifier()
    return ReminderEngine(MockScheduleSource(list(slots)), n, log), n


@pytest.mark.parametrize("now,expected", [
    (T0 - timedelta(minutes=31), []),
    (T0 - timedelta(minutes=30), [30]),  # window opens exactly at T-30
    (T0 - timedelta(minutes=11), [30]),
    (T0 - timedelta(minutes=10), [10]),  # exactly T-10
    (T0 - timedelta(seconds=1), [10]),
    (T0, []),  # already started
    (T0 + timedelta(minutes=1), []),
])
def test_due_windows(now, expected):
    due, _ = due_reminders([slot()], now)
    assert [r.offset_minutes for r in due] == expected
    assert all(r.due_at == T0 - timedelta(minutes=r.offset_minutes) for r in due)


@pytest.mark.parametrize("status", [SlotStatus.COMPLETED, SlotStatus.CANCELLED])
def test_completed_and_cancelled_are_excluded(status):
    due, superseded = due_reminders([slot(status=status)], T0 - timedelta(minutes=5))
    assert due == [] and superseded == []


def test_each_offset_is_sent_once_across_ticks():
    e, n = engine(slot())
    assert len(e.tick(T0 - timedelta(minutes=30)).sent) == 1
    again = e.tick(T0 - timedelta(minutes=29))
    assert again.sent == [] and len(again.already_sent) == 1
    assert len(e.tick(T0 - timedelta(minutes=10)).sent) == 1
    assert e.tick(T0 - timedelta(minutes=9)).sent == []
    assert [r.offset_minutes for r in n.sent] == [30, 10]


def test_catch_up_sends_only_the_latest_offset_and_never_the_stale_one():
    e, n = engine(slot())
    first = e.tick(T0 - timedelta(minutes=8))  # engine was down during T-30
    assert [r.offset_minutes for r in first.sent] == [10]
    assert [r.offset_minutes for r in first.superseded] == [30]
    assert e.tick(T0 - timedelta(minutes=7)).sent == []
    assert [r.offset_minutes for r in n.sent] == [10]


def test_rescheduled_slot_gets_fresh_reminders():
    log = InMemorySentLog()
    e1, n1 = engine(slot(), log=log)
    e1.tick(T0 - timedelta(minutes=30))
    moved = T0 + timedelta(hours=1)
    e2, n2 = engine(slot(starts_at=moved), log=log)
    assert [r.offset_minutes for r in e2.tick(moved - timedelta(minutes=30)).sent] == [30]


def test_same_instant_in_another_timezone_is_not_sent_twice():
    kst = timezone(timedelta(hours=9))
    same_instant = T0.astimezone(kst)  # 2026-11-09 19:00+09:00 == 10:00+00:00
    assert same_instant == T0 and same_instant.isoformat() != T0.isoformat()
    log = InMemorySentLog()
    e1, n1 = engine(slot(starts_at=T0), log=log)
    assert len(e1.tick(T0 - timedelta(minutes=30)).sent) == 1
    e2, n2 = engine(slot(starts_at=same_instant), log=log)  # source now reports the start in KST
    again = e2.tick((T0 - timedelta(minutes=29)).astimezone(kst))
    assert again.sent == [] and len(again.already_sent) == 1
    assert n2.sent == []


def test_failed_send_is_retried_next_tick():
    class Flaky(RecordingNotifier):
        calls = 0

        def send(self, reminder):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise ConnectionError("channel down")
            super().send(reminder)

    e, n = engine(slot(), notifier=Flaky())
    first = e.tick(T0 - timedelta(minutes=30))
    assert first.sent == [] and first.failed[0][1] == "ConnectionError"
    assert len(e.tick(T0 - timedelta(minutes=29)).sent) == 1 and len(n.sent) == 1


def test_on_sent_hook_runs_only_after_successful_send():
    hooked = []
    e = ReminderEngine(MockScheduleSource([slot()]), RecordingNotifier(), on_sent=hooked.append)
    e.tick(T0 - timedelta(minutes=30))
    assert [r.offset_minutes for r in hooked] == [30]


def test_naive_datetimes_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        due_reminders([slot()], datetime(2026, 11, 9, 9, 40))
    with pytest.raises(ValueError, match="timezone-aware"):
        due_reminders([slot(starts_at=datetime(2026, 11, 9, 10, 0))], T0 - timedelta(minutes=30))


def test_recipients_are_passed_through_unchanged():
    due, _ = due_reminders([slot()], T0 - timedelta(minutes=30))
    assert due[0].recipients == ("R1",)  # engine does not decide who is notified


def test_mock_demo_schedule():
    base = datetime(2026, 11, 9, 9, 0, tzinfo=timezone.utc)
    e, n = engine(*demo_slots(base))
    result = e.tick(base)
    by_slot = {r.slot_id: r.offset_minutes for r in result.sent}
    assert by_slot == {"MOCK-SLOT-1": 30, "MOCK-SLOT-2": 10}  # cancelled/completed/far-future excluded
    assert all(r.recipients == ("MOCK-RECIPIENT",) for r in n.sent)
