# Standalone MOCK reminder runner

## Scope

Reuses `ReminderEngine`, `ScheduleSource`, `Notifier`, and `SentLog` without changing
the engine or their contracts. `MockReminderRunner` constructs `MockScheduleSource`,
`RecordingNotifier`, and `InMemorySentLog` only. No DB, network delivery, API, ACL,
escalation policy, or Audit Trail integration is implemented. It is not registered
in `app.main` or Docker Compose. Importing the module does not start any threads.

## Installation and execution

From the repository root, use a dedicated virtual environment (Python 3.11+):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -m app.scheduler.runner --mode mock
```

On Linux/macOS, activate the virtual environment and run:

```sh
python -m pip install -r backend/requirements.txt
PYTHONPATH=backend python -m app.scheduler.runner --mode mock
```

`APScheduler==3.11.3` is pinned in backend requirements. Other existing dependencies
are unchanged; this is not a lock of every transitive dependency.

The default interval is 60 seconds, with the first tick scheduled immediately.
`--interval-seconds 1` is available for a shorter demo interval. Only `--mode mock`
is accepted. Startup builds fixture slots relative to the current UTC time, so the
first tick normally records two MOCK reminders (T-30 and T-10) in memory. Logs show
tick counts; no actual person is notified. The fixture is fixed at startup, not
regenerated on each tick. Stop with Ctrl+C (SIGINT); SIGTERM is also handled where
the operating system delivers it. Forced termination cannot guarantee cleanup.

## Lifecycle and limitations

- `start()` is idempotent while running. There is one stable Job ID, with
  `replace_existing=True`, `max_instances=1`, `coalesce=True`, one executor worker,
  and a nonblocking per-runner tick lock. These limit overlap in **this instance**.
- `stop()` stops new ticks and waits for active work; call it from the controlling
  thread, not inside a job callback. Repeated stop, including before start, is safe.
  A stopped runner is terminal: construct a new instance to run again.
- A tick exception is logged; the tick lock is released and later ticks continue.
  Existing notifier failures are retried by the engine while still due. This adds
  no durable retry queue, timeout, backoff, or delivery guarantee. A permanently
  blocked adapter can also block graceful shutdown.
- Job state, fixture reminders, and sent keys are in memory and lost on restart.
  Multiple runner instances/processes can each record the same reminder. No leader
  election, distributed lock, durable deduplication, or exactly-once guarantee.
- The engine's existing catch-up behavior sends only the latest reached offset;
  earlier offsets are superseded. This remains an implementation default, not a
  newly confirmed business policy. No escalation policy is chosen here.

## Future integration boundaries (not implemented)

| Interface | Required agreement / owner |
|---|---|
| `ScheduleSource.upcoming(now, horizon)` | Ready & Schedule owner: real slot ID, Action Item/session, aware start time, status, cancellation/rescheduling, recipients. Schedule API owner is still TBD. |
| `Notifier.send(reminder)` | Channel, intended recipients, successful delivery semantics, retry/idempotency, and escalation policy. Current implementation records only in memory. |
| `SentLog.contains/add` | DB owner (신예림): persistence and atomic claiming/unique keys. Existing check-send-add is insufficient for concurrent workers; adapter substitution alone cannot guarantee atomic delivery. |
| `ReminderEngine.on_sent` | Audit Trail owner (신예림): system actor, payload, transaction/failure semantics for NOTIFICATION_SENT. No audit callback is connected here. |

Do not turn this into a real service by just starting it inside each web worker.
Single-process ownership, persistence and recovery need separate agreed design.
DB models/Alembic, shared APIs, screens and actor rules remain with their owners.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest tests/backend/scheduler -q
git diff --check
```

Tests use actual APScheduler with Mock adapters, including a short interval smoke
test. Other tests pause the scheduler and use Events for deterministic concurrency
checks. They cover lifecycle, unique registration, overlap, failures/recovery and
the existing engine regressions. They do not validate a real DB, notification
channel, browser E2E, multi-process ownership, or persistent deduplication.
