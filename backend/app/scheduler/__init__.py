"""Reminder scheduler (담당: 최윤지) — T-30 / T-10 reminders before a CONFIRMED Front Room slot (contracts §3.4).

Status: **pure engine + MOCK runner + PostgreSQL runner (in-app notification only).**
- ``engine``: pure T-30/T-10 logic, no DB / APScheduler dependency.
- ``db``: reads ``schedule_slots`` (CONFIRMED, ACTION_ITEM), re-reads the Action Item's current assignee/reviewer
  at send time, records ``NOTIFICATION_SENT`` through the Audit Trail interface as ``system-scheduler``/``SYSTEM``
  (the 🔔 list of PR #95 reads it), deduplicates by ``(schedule_slot_id, reminder)``, and serializes runners with a
  PostgreSQL advisory lock.
- ``runner``: ``python -m app.scheduler.runner --mode mock|db``. No import starts a scheduler; the web app does not
  register it. See docs/scheduler-runner.md.
- Not implemented: mail/chat delivery, escalation (``ESCALATION_TRIGGERED``), backup recipients for inactive people.
"""
