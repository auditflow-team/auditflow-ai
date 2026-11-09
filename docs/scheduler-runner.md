# Reminder runner (T-30 / T-10)

담당: 최윤지. 일정 테이블은 신예림(PR #100, Alembic `0dfd5f8b58fd`), 일정 API·🔔 화면은 유수환 (contracts §3.4).

## Modes

| Mode | Source | Delivery / record | Dedup | Multi-runner |
|---|---|---|---|---|
| `--mode mock` | MOCK fixture slots in memory | `RecordingNotifier` (memory) | `InMemorySentLog` (lost on restart) | not protected |
| `--mode db` | `schedule_slots` (`DATABASE_URL`) | `NOTIFICATION_SENT` in Audit Trail | existing `NOTIFICATION_SENT` events | PostgreSQL advisory lock |

Both reuse `ReminderEngine` unchanged and share one APScheduler lifecycle
(`_IntervalReminderRunner`: one job ID, `max_instances=1`, `coalesce=True`, one worker, per-instance tick lock).
FastAPI `app.main` does not start a runner; importing does not start threads.
Docker Compose now starts a separate `scheduler` service after `migrate` succeeds. It reuses the backend image
and shared app DB configuration, runs DB mode at 60-second intervals, and has no search settings, cache mounts or ports.
See [infra/README.md](../infra/README.md#scheduler-자동-실행) for startup, logs and isolated verification.

The container uses `restart: unless-stopped`, `init: true`, and a 30-second stop grace period. SIGTERM invokes the
existing CLI shutdown; a blocked DB operation can exceed that grace period and be killed. `DB tick`/error/lock-skip
logs show activity; container Running and the API health endpoint do not certify scheduler health. A caught DB
error leaves the process running and retries on a later tick. Log rotation is 10 MB per file, at most 3 files.
Manual CLI execution below is an alternative; normally use one runner per environment, even though the lock
and durable event checks suppress duplicates across cooperating runners. No exactly-once guarantee is added.

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -m app.scheduler.runner --mode mock
$env:DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5432/<db>"   # 실제로 알림을 기록할 DB
.\.venv\Scripts\python.exe -m app.scheduler.runner --mode db --interval-seconds 60
```

## DB mode behavior (`backend/app/scheduler/db.py`)

One tick = one DB transaction:

1. `pg_try_advisory_xact_lock(ADVISORY_LOCK_KEY)`. Not acquired → another runner is working → tick skipped
   (returns `None`). The lock is released at commit/rollback, also if the process dies (connection closes).
2. **Source**: `status = 'CONFIRMED'` and `kind = 'ACTION_ITEM'` slots with `starts_at` in `[now, now + 31 min]`.
   The audit session must be `ACTIVE`; closed sessions are excluded (main PR #107).
   `CANCELLED` slots are never read; `FIXED`/`BREAK` slots have no Action Item and get no reminder.
   DB `CONFIRMED` is mapped to the engine's `SCHEDULED`.
3. **Engine** (unchanged): offset `m` is due when `starts_at - m <= now < starts_at`; after downtime only the
   latest reached offset is sent (catch-up default, not a team policy).
4. **Dedup**: `(schedule_slot_id, reminder)` — an existing `NOTIFICATION_SENT` with `entity_id = slot id` and
   `payload.reminder = "T-30"|"T-10"` (read via `list_events`). Survives restarts. A rescheduled slot is a new
   slot (cancel + new, contracts §3.4), so it gets fresh reminders.
5. **Send** (re-read at send time, same transaction):
   - slot row `SELECT … FOR SHARE`: must still be `CONFIRMED` at the same `starts_at`. A concurrent cancel waits
     until this tick commits, so a reminder is never recorded after the cancel committed.
   - recipients = the Action Item's **current** `assignee_id` (담당자) and `reviewer_id` (책임자).
   - `ensure_session_open` rechecks/holds the session `FOR SHARE` until commit. If closure committed first,
     no reminder is recorded; if the tick locked first, the close API waits for that tick to commit.
6. `record_event(NOTIFICATION_SENT)` inside a savepoint; all events commit together at the end of the tick.
   If the commit fails, nothing is recorded and the next tick retries.

### Recipients

- `reviewer_id` = Action Item's 책임자, the person who decides 책임자 검토 (`QA_REVIEW`, ADR-011 P6 — confirmed by
  the team per 2026-11-09). Not the QA release approver; not `people.reviewer_id` (the registry default, copied
  only at assignment).
- Missing `reviewer_id`/`assignee_id` is **not filled in** (no guess, no fallback to registry values). The DB CHECK
  makes both mandatory from `ASSIGNED`, so for `AUDIT_READY` items this should not happen.
- Inactive people are skipped; **no substitute** (backup delegation is TBD, contracts §9). Skips are listed in
  `payload.skipped_recipients` with `reason` `NOT_ASSIGNED` or `INACTIVE`.
- Nobody left → nothing recorded; counted as failed (`NoActiveRecipient`) and retried each tick while still due.

### System actor

`actor_id = "system-scheduler"`, `role = "SYSTEM"`, `department_code = null`. Used only for events this runner
writes. It cannot authenticate an API request: `verify_actor` rejects role `SYSTEM` (`UNKNOWN_ROLE`) and the id is
not in `people` (`NOT_REGISTERED`); `people.roles` CHECK does not allow `SYSTEM`, so it cannot be registered.

### `NOTIFICATION_SENT` record

`entity_type = "schedule_slot"`, `entity_id` = slot id, `audit_session_id` = slot's session.

| payload field | value |
|---|---|
| `schedule_slot_id`, `action_item_id`, `display_no`, `auditor_id` | from slot / Action Item |
| `reminder` | `"T-30"` / `"T-10"` (dedup key with slot id) |
| `offset_minutes` | `30` / `10` (number; read by the 🔔 rule 7) |
| `starts_at`, `due_at` | UTC ISO 8601 |
| `assignee_id`, `reviewer_id` | values read at send time |
| `recipients` | person_id list that was notified (read by the 🔔 rule 7) |
| `skipped_recipients` | `[{role, person_id, reason}]` |
| `channel` | `"IN_APP"` |

PR #95 compatibility (`frontend/src/features/notifications/rules.ts`): rule 7 shows the event to a viewer whose
`actor_id` is in `payload.recipients`; title uses `offset_minutes`; the Action Item is taken from
`payload.action_item_id` because `entity_type` is not `action_item`. Checked with real API output of a DB run fed
into the actual `notificationsFor` (2026-11-09): val-1/ASSIGNEE and qa-1/REVIEWER see "A-01 Front Room 시작 30분 전입니다"
and "… 10분 전입니다"; head-1/QA and lead-1/SCHEDULER see none. Display note: the bell's `whoLabel` maps only
`actor_id === "system"` to "시스템", so this shows `system-scheduler · SYSTEM` (UI owner: 유수환).

## Limitations and remaining risks

- **Audit Trail alone cannot guarantee exactly-once.** `audit_events` has no unique key on
  `(entity_id, payload.reminder)`; dedup is check-then-insert and is correct only while every writer of
  scheduler `NOTIFICATION_SENT` goes through this runner and its advisory lock. A runner built differently, a
  different lock key, or manual inserts can duplicate. A DB unique constraint (or a sent-reminder table) would be
  the real guarantee — that is a DB schema change (신예림), not done here.
- In-app "delivery" *is* the INSERT, so delivery and its record commit together. This does not establish an
  exactly-once guarantee without a DB uniqueness constraint. For external mail/chat, send-before-commit can
  duplicate after a crash; send-after-commit can lose delivery. Neither is implemented here.
- A tick that cannot commit (DB down, lock lost on disconnect) records nothing; the next tick retries while the
  window is still open. If the runner is down past `starts_at`, the reminder is dropped (no late reminders).
- Runner down through the T-30 window → only T-10 is sent (catch-up default).
- No escalation (`ESCALATION_TRIGGERED`), no backup recipients, no retry backoff. A blocked DB call can block
  graceful shutdown.
- APScheduler state is in memory; the DB is the only durable state. Run one runner process per environment; the
  lock makes extra runners skip, it is not leader election.
- `SYSTEM` and `NOTIFICATION_SENT` are documented in contracts §1 / §6 by main PR #108 (PROPOSED,
  신예림 proposal / 최윤지 agreement, 유수환 confirmation pending). This PR adds missing payload details and
  registers direct reads in §8 as implementation / PROPOSED without changing that confirmation status.
- Session closure leaves slot history unchanged. Both schedule write endpoints reuse `ensure_session_open`
  to reject changes to CLOSED sessions with 409; the runner excludes/rechecks closed sessions before recording.

## Verification

DB tests need a throwaway PostgreSQL (`TEST_DATABASE_URL`; tables are dropped and recreated per test).

```sh
TEST_DATABASE_URL=postgresql+psycopg://postgres@<test-host>:5432/<test-db> python -m pytest tests/backend/scheduler -q
```

`tests/backend/scheduler/test_reminders_with_db.py` (real DB): T-30/T-10, catch-up, CANCELLED and FIXED skipped,
cancel between T-30 and T-10, cancel+replan, rerun/restart dedup, recipients re-read after change, inactive and
missing recipients, advisory lock (second runner skips; cancel waits on `FOR SHARE`), 6 concurrent ticks,
Asia/Seoul session timezone, system actor rejected, `/audit-events` output shape for the 🔔 rule.
`test_reminder_engine.py` / `test_runner.py`: engine and MOCK runner (no DB needed by those tests themselves).
`test_schedule_api_e2e.py`: real FastAPI HTTP handlers and PostgreSQL plus `run_db_tick(engine, now)`;
API placement/list/audit query, KST/UTC T-30/T-10 and repeat ticks, cancellation before/after T-30,
cancel + replan with a new slot ID, changed/inactive recipients, permission/duplicate/overlap rejection,
and both commit orders of concurrent API cancellation versus a tick (including observed PostgreSQL lock wait).
Also covers CLOSED-session placement/cancellation rejection and reminder suppression, including both commit
orders of the real close API versus a tick.
Prerequisite AUDIT_READY items and people are test fixtures; schedule placement/cancellation use the API.
Not covered: mail/chat delivery, browser E2E, full prerequisite Action Item workflow.

`infra/e2e/scheduler_compose_e2e.py --image <private-current-backend-image> --regression` checks the real Compose
service in a random disposable project: migration ordering/automatic first tick, real interval T-30/T-10 events,
restart and unexpected-exit recovery with persistent duplicate suppression, SIGTERM exit 0, then the existing
Scheduler and full Backend suites with the runner stopped. It uses no existing development/RAG DB or volume.
See the infra README for the private image build and cleanup boundaries. Browser notification E2E remains separate.
