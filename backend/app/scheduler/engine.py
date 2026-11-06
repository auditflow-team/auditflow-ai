"""T-30 / T-10 reminder engine. Pure logic: no DB, no network, no APScheduler.

Rules (from the Ready & Schedule scenario, docs/e2e-demo-scenario.md 장면 5: "30분 전·10분 전 알림"):
- A slot gets at most one reminder per offset (30 and 10 minutes before ``starts_at``).
- A reminder for offset ``m`` is due when ``starts_at - m <= now < starts_at``.
- Only ``SCHEDULED`` slots are considered; ``COMPLETED`` / ``CANCELLED`` slots and slots that already started
  get nothing.
- Catch-up (engine default, not a team policy): if the engine was down and both windows have passed, only the
  most recent offset is sent and the older one is recorded as superseded, so nobody gets two pings at once.
- Idempotency key = (slot_id, offset, starts_at in UTC). The same instant written with a different UTC offset is
  the same key; if a slot is moved to another time, it gets fresh reminders.
- A reminder is marked as sent only after ``Notifier.send`` returns; a failed send is retried on the next tick.

Recipients and escalation are NOT decided here (see package docstring).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Protocol
import logging
import uuid

logger = logging.getLogger(__name__)

OFFSETS_MINUTES = (30, 10)  # T-30, T-10


class SlotStatus(StrEnum):
    SCHEDULED = "SCHEDULED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class ScheduledSlot:
    slot_id: str
    action_item_id: uuid.UUID
    starts_at: datetime  # timezone-aware
    status: SlotStatus
    recipients: tuple[str, ...] = ()  # opaque; who gets notified is decided by the source (policy TBD)
    audit_session_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Reminder:
    slot_id: str
    action_item_id: uuid.UUID
    offset_minutes: int
    starts_at: datetime
    due_at: datetime
    recipients: tuple[str, ...]

    @property
    def key(self) -> tuple[str, int, str]:
        # Normalise to UTC so the same instant written with different offsets (e.g. +00:00 vs +09:00) is one key.
        return (self.slot_id, self.offset_minutes, self.starts_at.astimezone(timezone.utc).isoformat())


class ScheduleSource(Protocol):
    def upcoming(self, now: datetime, horizon: timedelta) -> Iterable[ScheduledSlot]:
        """Slots whose start is within [now, now + horizon]. Implemented by the Ready & Schedule owner (TBD)."""


class Notifier(Protocol):
    def send(self, reminder: Reminder) -> None:
        """Deliver one reminder. Raise on failure (the engine retries on the next tick)."""


class SentLog(Protocol):
    def contains(self, key: tuple) -> bool: ...

    def add(self, key: tuple) -> None: ...


class InMemorySentLog:
    """MOCK sent-reminder store (lost on restart). A durable store needs a DB table (신예림)."""

    def __init__(self):
        self._keys: set[tuple] = set()

    def contains(self, key: tuple) -> bool:
        return key in self._keys

    def add(self, key: tuple) -> None:
        self._keys.add(key)


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


def due_reminders(slots: Iterable[ScheduledSlot], now: datetime) -> tuple[list[Reminder], list[Reminder]]:
    """Return (due, superseded). ``superseded`` are older offsets skipped by catch-up."""
    now = _aware(now, "now")
    due, superseded = [], []
    for slot in slots:
        starts_at = _aware(slot.starts_at, f"slot {slot.slot_id} starts_at")
        if slot.status != SlotStatus.SCHEDULED or now >= starts_at:
            continue
        reached = [m for m in sorted(OFFSETS_MINUTES, reverse=True) if now >= starts_at - timedelta(minutes=m)]
        if not reached:
            continue
        make = lambda m: Reminder(slot.slot_id, slot.action_item_id, m, starts_at,
                                  starts_at - timedelta(minutes=m), slot.recipients)
        latest = min(reached)  # the closest offset to the start, e.g. 10 when both 30 and 10 have passed
        due.append(make(latest))
        superseded.extend(make(m) for m in reached if m != latest)
    return due, superseded


@dataclass
class TickResult:
    sent: list[Reminder] = field(default_factory=list)
    already_sent: list[Reminder] = field(default_factory=list)
    superseded: list[Reminder] = field(default_factory=list)
    failed: list[tuple[Reminder, str]] = field(default_factory=list)


class ReminderEngine:
    HORIZON = timedelta(minutes=max(OFFSETS_MINUTES) + 1)

    def __init__(self, source: ScheduleSource, notifier: Notifier, sent_log: SentLog | None = None,
                 on_sent: Callable[[Reminder], None] | None = None):
        self.source, self.notifier = source, notifier
        self.sent_log = sent_log if sent_log is not None else InMemorySentLog()
        self.on_sent = on_sent  # e.g. Audit Trail NOTIFICATION_SENT once actor/payload are agreed

    def tick(self, now: datetime) -> TickResult:
        now = _aware(now, "now")
        result = TickResult()
        due, superseded = due_reminders(self.source.upcoming(now, self.HORIZON), now)
        for reminder in superseded:
            if not self.sent_log.contains(reminder.key):
                self.sent_log.add(reminder.key)  # never send a stale reminder later
                result.superseded.append(reminder)
        for reminder in due:
            if self.sent_log.contains(reminder.key):
                result.already_sent.append(reminder)
                continue
            try:
                self.notifier.send(reminder)
            except Exception as exc:  # retry next tick; do not mark as sent
                logger.warning("reminder send failed for %s: %s", reminder.key, exc)
                result.failed.append((reminder, type(exc).__name__))
                continue
            self.sent_log.add(reminder.key)
            result.sent.append(reminder)
            if self.on_sent is not None:
                self.on_sent(reminder)
        return result
