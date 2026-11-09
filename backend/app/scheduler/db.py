"""PostgreSQL adapters for the reminder engine (담당: 최윤지). Reads ``schedule_slots``; writes only via Audit Trail.

Plugs the existing ``ReminderEngine`` into the real DB without changing the engine:

- ``PostgresScheduleSource``: ``CONFIRMED`` ``ACTION_ITEM`` slots starting within the horizon (contracts §3.4).
  ``CANCELLED`` slots are never returned. ``FIXED``/``BREAK`` slots have no Action Item and get no reminder.
- ``AuditTrailNotifier``: the in-app 🔔 list (PR #95) reads ``NOTIFICATION_SENT`` from the Audit Trail, so "delivery"
  here *is* recording that event through ``record_event``. Right before recording it re-reads, in the same
  transaction, the slot (must still be ``CONFIRMED`` at the same time; row is held ``FOR SHARE`` until commit so a
  concurrent cancel waits) and the Action Item's *current* ``assignee_id``/``reviewer_id`` (contracts §3.4).
- ``AuditTrailSentLog``: duplicate check by ``(schedule_slot_id, reminder)`` over existing ``NOTIFICATION_SENT``
  events, read through ``list_events``. ``add`` is a no-op: the recorded event itself is the durable mark.
- ``run_db_tick``: one transaction per tick, guarded by a transaction-level PostgreSQL advisory lock so only one
  runner (any process) works at a time; a runner that cannot take the lock skips the tick.

Recipients (contracts §3.4, ADR-011 P6): the Action Item's current 담당자 (``assignee_id``) and 책임자
(``reviewer_id`` = the person who does 책임자 검토 / ``QA_REVIEW``). Not the QA release approver, not
``people.reviewer_id`` (the registry default copied at assignment). A missing ``reviewer_id`` is never filled in;
inactive people are skipped and no backup is substituted (``backup_id`` delegation is TBD, contracts §9). Skips are
listed in ``payload.skipped_recipients``. With nobody left the send fails and is retried while still due.

Limits (see docs/scheduler-runner.md): Audit Trail has no unique key for reminders; exactly-once is not guaranteed.
Duplicate suppression depends on every writer using this advisory lock and checking the existing events.
In-app delivery is the event INSERT itself. External delivery (mail, chat) needs a separate reliability design.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from app.db.enums import AuditSessionStatus, ScheduleSlotKind, ScheduleSlotStatus
from app.db.models import ActionItem, AuditSession, Person, ScheduleSlot
from app.governance.audit_trail import ActorContext, EventType, list_events, record_event
from app.governance.session_guard import ensure_session_open
from app.scheduler.engine import Reminder, ReminderEngine, ScheduledSlot, SlotStatus, TickResult

logger = logging.getLogger(__name__)

# System actor for scheduler-written events only. Not in `people` (its role is not an allowed people role), so
# verify_actor rejects it: it can never authenticate an API request.
SYSTEM_ACTOR = ActorContext("system-scheduler", "SYSTEM", None)
ENTITY_TYPE = "schedule_slot"
CHANNEL = "IN_APP"  # the 🔔 list reads the Audit Trail (PR #95); no mail/chat delivery
# One fixed key for every reminder runner (ASCII "AFSCHREM"). pg_try_advisory_xact_lock: released at commit/rollback.
ADVISORY_LOCK_KEY = 0x41465343_4852454D


def reminder_label(offset_minutes: int) -> str:
    return f"T-{offset_minutes}"


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


class NoActiveRecipient(RuntimeError):
    """Nobody to notify (both missing or inactive). The engine counts it as failed and retries while due."""


class SlotNoLongerDue(RuntimeError):
    """Slot was cancelled or is gone between listing and sending. Not sent; it will not be listed again."""


class PostgresScheduleSource:
    def __init__(self, session: Session):
        self.session = session

    def upcoming(self, now: datetime, horizon: timedelta) -> list[ScheduledSlot]:
        rows = self.session.scalars(
            select(ScheduleSlot)
            .join(AuditSession, AuditSession.id == ScheduleSlot.audit_session_id)
            .where(
                AuditSession.status == AuditSessionStatus.ACTIVE.value,
                ScheduleSlot.status == ScheduleSlotStatus.CONFIRMED.value,
                ScheduleSlot.kind == ScheduleSlotKind.ACTION_ITEM.value,
                ScheduleSlot.starts_at >= now,
                ScheduleSlot.starts_at <= now + horizon,
            )
            .order_by(ScheduleSlot.starts_at, ScheduleSlot.id)
        )
        # DB CONFIRMED = engine SCHEDULED (the engine predates contracts §3.4). Recipients are resolved at send time.
        return [
            ScheduledSlot(str(r.id), r.action_item_id, r.starts_at, SlotStatus.SCHEDULED, (), r.audit_session_id)
            for r in rows
        ]


class AuditTrailSentLog:
    def __init__(self, session: Session):
        self.session = session

    def contains(self, key: tuple) -> bool:
        slot_id, offset_minutes = key[0], key[1]
        events = list_events(
            self.session, entity_type=ENTITY_TYPE, entity_id=slot_id,
            event_types=[EventType.NOTIFICATION_SENT], limit=500,
        )  # fmt: skip
        return any(e.payload.get("reminder") == reminder_label(offset_minutes) for e in events)

    def add(self, key: tuple) -> None:
        """No-op: the NOTIFICATION_SENT event written by AuditTrailNotifier is the record. Superseded (catch-up)
        offsets need no mark: once a later offset is reached the engine never makes the earlier one due again."""


class AuditTrailNotifier:
    def __init__(self, session: Session):
        self.session = session

    def _recipients(self, item: ActionItem) -> tuple[list[str], list[dict]]:
        recipients, skipped = [], []
        for role, person_id in (("ASSIGNEE", item.assignee_id), ("REVIEWER", item.reviewer_id)):
            if person_id is None:
                skipped.append({"role": role, "person_id": None, "reason": "NOT_ASSIGNED"})
                continue
            person = self.session.get(Person, person_id, populate_existing=True)
            if person is None or not person.active:
                skipped.append({"role": role, "person_id": person_id, "reason": "INACTIVE"})
            elif person_id not in recipients:
                recipients.append(person_id)
        return recipients, skipped

    def send(self, reminder: Reminder) -> None:
        slot = self.session.scalars(
            select(ScheduleSlot).where(ScheduleSlot.id == uuid.UUID(reminder.slot_id))
            .with_for_update(read=True).execution_options(populate_existing=True)
        ).one_or_none()  # fmt: skip
        if (
            slot is None
            or slot.status != ScheduleSlotStatus.CONFIRMED.value
            or slot.starts_at != reminder.starts_at
            or slot.action_item_id is None
        ):
            raise SlotNoLongerDue(f"slot {reminder.slot_id} is not CONFIRMED at {reminder.starts_at} any more")
        # Serialize with session closure as well as slot cancellation (main PR #107).
        ensure_session_open(self.session, slot.audit_session_id)
        item = self.session.get(ActionItem, slot.action_item_id, populate_existing=True)
        recipients, skipped = self._recipients(item)
        if not recipients:
            raise NoActiveRecipient(f"no active assignee/reviewer for action item {item.id}")
        with self.session.begin_nested():  # a failed INSERT undoes only this reminder, not the whole tick
            record_event(
                self.session,
                event_type=EventType.NOTIFICATION_SENT,
                actor=SYSTEM_ACTOR,
                entity_type=ENTITY_TYPE,
                entity_id=slot.id,
                audit_session_id=slot.audit_session_id,
                payload={
                    "schedule_slot_id": slot.id,
                    "action_item_id": item.id,
                    "display_no": item.display_no,
                    "auditor_id": slot.auditor_id,
                    "reminder": reminder_label(reminder.offset_minutes),
                    "offset_minutes": reminder.offset_minutes,
                    "starts_at": _utc_iso(slot.starts_at),
                    "due_at": _utc_iso(reminder.due_at),
                    "assignee_id": item.assignee_id,
                    "reviewer_id": item.reviewer_id,
                    "recipients": recipients,
                    "skipped_recipients": skipped,
                    "channel": CHANNEL,
                },
            )


def run_db_tick(engine: Engine, now: datetime) -> TickResult | None:
    """One tick in one transaction. Returns None when another runner holds the advisory lock (tick skipped).

    Everything commits together at the end; if the commit fails nothing is recorded and the next tick retries.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    with Session(engine) as session, session.begin():
        if not session.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": ADVISORY_LOCK_KEY}):
            logger.info("reminder tick skipped: another runner holds the advisory lock")
            return None
        reminder_engine = ReminderEngine(
            PostgresScheduleSource(session), AuditTrailNotifier(session), AuditTrailSentLog(session)
        )
        return reminder_engine.tick(now)
