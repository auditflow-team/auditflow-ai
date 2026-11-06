"""Reminder scheduler engine (담당: 최윤지) — T-30 / T-10 reminders before a scheduled Front Room slot.

Status: **pure engine + standalone MOCK runner; no real service integration.**
- The schedule data and Ready & Schedule API are TBD (contracts §3.3, 유수환); a ``ScheduleSource`` interface is
  used instead, with a clearly marked MOCK source for tests and demos.
- Notification channel, recipients and escalation policy are not decided; recipients are opaque values supplied
  by the source and escalation is not implemented.
- ``python -m app.scheduler.runner --mode mock`` runs an APScheduler interval job calling the engine.
  No import starts a scheduler; the web app does not register it. See docs/scheduler-runner.md.
  The engine itself still has no APScheduler dependency.
- The sent-reminder log is in memory (MOCK); a durable job/sent store needs a DB table (신예림) — ADR-001 open item.
- ``NOTIFICATION_SENT`` / ``ESCALATION_TRIGGERED`` (contracts §6.1) are not recorded yet: the scheduler's actor
  (role) and the payload are TBD. An optional ``on_sent`` hook is provided for that wiring.
"""
