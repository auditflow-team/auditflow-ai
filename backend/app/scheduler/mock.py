"""MOCK schedule source and notifier (tests / demo only). Not real Ready & Schedule data.

The real source must come from the Ready & Schedule API / tables (contracts §3.3 TBD, 유수환) and the
recipients from the agreed assignment data (assignee/reviewer, contracts §3.1). Nothing here is persisted.
"""

from datetime import datetime, timedelta
import uuid

from app.scheduler.engine import Reminder, ScheduledSlot, SlotStatus

MOCK_RECIPIENT = "MOCK-RECIPIENT"


class MockScheduleSource:
    def __init__(self, slots: list[ScheduledSlot]):
        self.slots = list(slots)

    def upcoming(self, now: datetime, horizon: timedelta):
        return [s for s in self.slots if now <= s.starts_at <= now + horizon]


class RecordingNotifier:
    """MOCK notifier: keeps reminders in memory instead of delivering them."""

    def __init__(self):
        self.sent: list[Reminder] = []

    def send(self, reminder: Reminder) -> None:
        self.sent.append(reminder)


def demo_slots(base: datetime) -> list[ScheduledSlot]:
    """MOCK slots around ``base`` (timezone-aware), modelled on the demo scenario (장면 5)."""
    item = lambda n: uuid.uuid5(uuid.NAMESPACE_URL, f"mock-action-item-{n}")
    return [
        ScheduledSlot("MOCK-SLOT-1", item(1), base + timedelta(minutes=30), SlotStatus.SCHEDULED, (MOCK_RECIPIENT,)),
        ScheduledSlot("MOCK-SLOT-2", item(2), base + timedelta(minutes=10), SlotStatus.SCHEDULED, (MOCK_RECIPIENT,)),
        ScheduledSlot("MOCK-SLOT-3", item(3), base + timedelta(minutes=20), SlotStatus.CANCELLED, (MOCK_RECIPIENT,)),
        ScheduledSlot("MOCK-SLOT-4", item(4), base + timedelta(minutes=5), SlotStatus.COMPLETED, (MOCK_RECIPIENT,)),
        ScheduledSlot("MOCK-SLOT-5", item(5), base + timedelta(minutes=90), SlotStatus.SCHEDULED, (MOCK_RECIPIENT,)),
    ]
