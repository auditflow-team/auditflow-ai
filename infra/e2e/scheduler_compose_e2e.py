"""Verify the real Compose scheduler in a new, disposable project (stdlib only).

Never reads infra/.env or uses the auditflow-dev/RAG containers, networks or volumes.
Build a private image tag from infra/backend.Dockerfile first; see infra/README.md.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import uuid


REPO = Path(__file__).resolve().parents[2]
COMMAND = ["python", "-m", "app.scheduler.runner", "--mode", "db", "--interval-seconds", "60"]

# Only synthetic prerequisites/slots in this script's new DB. No seed_demo_session.
FIXTURE = r'''
import json
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from app.db.session import get_engine
from app.db.models import ActionItem, AuditRequest, AuditSession, Auditor, Person, ScheduleSlot
with Session(get_engine()) as s, s.begin():
    s.add_all([
        Person(person_id="compose-reviewer", name="Test reviewer", department_code="QA", roles=["REVIEWER"]),
        Person(person_id="compose-assignee", name="Test assignee", department_code="VAL", roles=["ASSIGNEE"]),
    ])
    audit = AuditSession(code="SCHEDULER-COMPOSE-TEST", title="Disposable test", audit_date=datetime.now(timezone.utc).date())
    s.add(audit)
    s.flush()
    auditor = Auditor(audit_session_id=audit.id, code="A", name="Test auditor")
    s.add(auditor)
    s.flush()
    request = AuditRequest(audit_session_id=audit.id, auditor_id=auditor.auditor_id, raw_text="Synthetic test")
    s.add(request)
    s.flush()
    for n, minutes in enumerate((25, 5), 1):
        item = ActionItem(audit_session_id=audit.id, audit_request_id=request.id, title=f"Test {n}",
                          display_no=f"A-{n:02}", source="MANUAL", status="AUDIT_READY",
                          assignee_id="compose-assignee", reviewer_id="compose-reviewer")
        s.add(item)
        s.flush()
        start = datetime.now(timezone.utc) + timedelta(minutes=minutes)
        s.add(ScheduleSlot(audit_session_id=audit.id, auditor_id=auditor.auditor_id, action_item_id=item.id,
                           kind="ACTION_ITEM", status="CONFIRMED", starts_at=start, ends_at=start+timedelta(minutes=1)))
print(json.dumps({"synthetic_items": 2}))
'''

SNAPSHOT = r'''
import json
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.db.session import get_engine
from app.db.models import AuditEvent
with Session(get_engine()) as s:
    rows = s.scalars(select(AuditEvent).where(AuditEvent.event_type == "NOTIFICATION_SENT").order_by(AuditEvent.id))
    print(json.dumps([{"id": str(e.id), "slot": e.entity_id, "reminder": e.payload["reminder"],
                       "recipients": e.payload["recipients"]} for e in rows]))
'''

KILL_RUNNER = r'''
import os, signal
from pathlib import Path
pids = []
for p in Path("/proc").glob("[0-9]*"):
    try:
        if p.name != "1" and b"app.scheduler.runner" in (p / "cmdline").read_bytes().split(b"\0"):
            pids.append(int(p.name))
    except FileNotFoundError:
        pass
assert len(pids) == 1, pids
os.kill(pids[0], signal.SIGKILL)
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="Private image tag built from the current backend Dockerfile")
    parser.add_argument("--regression", action="store_true", help="Also run Scheduler and full Backend pytest suites")
    args = parser.parse_args()
    project = "auditflow-scheduler-check-" + uuid.uuid4().hex[:12]
    password = secrets.token_hex(16)
    # Explicit temporary --env-file, and remove ambient interpolation/profile/project settings.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("COMPOSE_", "POSTGRES_", "RAG", "SEARCH_", "HF_", "DATABASE_URL", "TEST_DATABASE_URL", "BACKEND_PORT", "FRONTEND_PORT"))}

    def run(*cmd: str, timeout: int = 180, combined: bool = False, stream: bool = False,
            allowed: tuple[int, ...] = (0,)) -> str:
        result = subprocess.run(cmd, cwd=REPO, env=env, text=True, encoding="utf-8", errors="replace",
                                capture_output=not stream, timeout=timeout)
        if result.returncode not in allowed:
            output = ((result.stdout or "") + (result.stderr or "")).replace(password, "<test-password>")
            raise RuntimeError(f"{cmd[0]} exited {result.returncode}: {output}")
        return (result.stdout or "") + ((result.stderr or "") if combined else "")

    def wait_for(check, label: str, timeout: int = 90):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = check()
            if value:
                print(f"PASS {label}", flush=True)
                return value
            time.sleep(1)
        raise TimeoutError(label)

    # Do not silently test a stale image: check all Python app, migration and seed code.
    files = sorted(str(p.relative_to(REPO / "backend")).replace("\\", "/")
                   for root in ("app", "alembic", "scripts")
                   for p in (REPO / "backend" / root).rglob("*.py"))
    expected = {p: hashlib.sha256((REPO / "backend" / p).read_bytes()).hexdigest() for p in files}
    manifest_code = ("import hashlib,json; from pathlib import Path; files=" + repr(files)
                     + "; print(json.dumps({p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files}))")
    actual = json.loads(run("docker", "run", "--rm", "--network", "none", "--entrypoint", "python",
                            args.image, "-c", manifest_code))
    assert actual == expected, "Image code differs from this worktree; rebuild a private image tag"

    with tempfile.TemporaryDirectory(prefix="auditflow-scheduler-compose-") as temp:
        temp = Path(temp)
        env_file = temp / "test.env"
        env_file.write_text(f"POSTGRES_USER=postgres\nPOSTGRES_PASSWORD={password}\nPOSTGRES_DB=scheduler_compose_test\n", encoding="utf-8")
        source = ["docker", "compose", "--env-file", str(env_file), "-p", project,
                  "-f", str(REPO / "infra/docker-compose.yml")]
        rendered = json.loads(run(*source, "config", "--format", "json"))
        scheduler = rendered["services"]["scheduler"]
        assert scheduler["image"] == rendered["services"]["backend"]["image"] == rendered["services"]["migrate"]["image"]
        assert scheduler["environment"] == rendered["services"]["migrate"]["environment"]
        assert scheduler["environment"]["DATABASE_URL"] == rendered["services"]["backend"]["environment"]["DATABASE_URL"]
        assert set(scheduler["environment"]) == {"DATABASE_URL", "PYTHONUTF8"}
        assert scheduler["command"] == COMMAND and scheduler["restart"] == "unless-stopped"
        assert scheduler["init"] and scheduler["stop_grace_period"] == "30s"
        assert scheduler["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
        assert not scheduler.get("volumes") and not scheduler.get("ports") and not scheduler.get("build")
        print("PASS production Compose contract (shared image/DB; no RAG settings or mounts)", flush=True)

        # Keep the real commands/dependency/restart settings. Only replace the image tag and isolate resources.
        services = {name: copy.deepcopy(rendered["services"][name]) for name in ("db", "migrate", "scheduler")}
        services["db"].pop("ports", None)  # no host ports, even for the test DB
        for name, service in services.items():
            assert not service.get("container_name"), "Static container names would break isolation"
            if name != "db":
                service["image"] = args.image
                service.pop("build", None)
        config = temp / "compose.json"
        config.write_text(json.dumps({"name": project, "services": services,
                                      "volumes": {"pgdata": {}}, "networks": {"default": {}}}), encoding="utf-8")
        compose = ["docker", "compose", "--env-file", str(env_file), "-p", project, "-f", str(config)]
        run(*compose, "config", "--quiet")
        for resource, listing in (("container", "ps"), ("network", "ls"), ("volume", "ls")):
            cmd = ["docker", "ps", "-aq"] if resource == "container" else ["docker", resource, listing, "-q"]
            if run(*cmd, "--filter", f"label=com.docker.compose.project={project}").strip():
                raise RuntimeError("Project already exists; refusing to reuse or clean up its resources")

        started = False
        try:
            started = True
            print(f"START disposable project {project}", flush=True)
            run(*compose, "up", "-d", "scheduler")
            scheduler_id = run(*compose, "ps", "-q", "scheduler").strip()
            migrate_id = run(*compose, "ps", "-aq", "migrate").strip()

            def state(cid):
                return json.loads(run("docker", "inspect", cid))[0]

            migration = state(migrate_id)["State"]
            initial = state(scheduler_id)["State"]
            assert migration["ExitCode"] == 0 and migration["Status"] == "exited"
            assert migration["FinishedAt"] <= initial["StartedAt"]

            def fresh_tick():
                info = state(scheduler_id)
                if not info["State"]["Running"]:
                    return False
                logs = run("docker", "logs", "--since", info["State"]["StartedAt"], scheduler_id, combined=True)
                return "DB tick:" in logs

            wait_for(fresh_tick, "migration succeeded before automatic runner start / first DB tick")
            run(*compose, "exec", "-T", "scheduler", "python", "-c", FIXTURE)

            def snapshot():
                return json.loads(run(*compose, "exec", "-T", "scheduler", "python", "-c", SNAPSHOT))

            events = wait_for(lambda: (rows if len(rows := snapshot()) == 2 else False), "real interval produces two reminders")
            assert {r["reminder"] for r in events} == {"T-30", "T-10"}
            assert all(r["recipients"] == ["compose-assignee", "compose-reviewer"] for r in events)
            run(*compose, "restart", "scheduler")
            wait_for(fresh_tick, "explicit restart runs a fresh tick")
            assert snapshot() == events, "Restart duplicated a reminder"
            print("PASS persisted duplicate suppression after restart", flush=True)

            # Prove the daemon policy, not just an operator restart. Give it 10s of stable uptime first.
            time.sleep(11)
            before = state(scheduler_id)["RestartCount"]
            # Kill the Python child of init from inside the container, not via an operator stop/kill API.
            # The exec connection may itself be terminated as init propagates the child's exit.
            run(*compose, "exec", "-T", "scheduler", "python", "-c", KILL_RUNNER, allowed=(0, 137))
            wait_for(lambda: state(scheduler_id)["RestartCount"] > before and state(scheduler_id)["State"]["Running"],
                     "unless-stopped restarts an unexpectedly killed runner")
            wait_for(fresh_tick, "automatic restart runs a fresh tick")
            assert snapshot() == events, "Automatic restart duplicated a reminder"
            run(*compose, "stop", "scheduler")
            stopped = state(scheduler_id)["State"]
            assert stopped["Status"] == "exited" and stopped["ExitCode"] == 0, stopped
            assert "Scheduler has been shut down" in run("docker", "logs", scheduler_id, combined=True)
            print("PASS SIGTERM / graceful shutdown exits 0", flush=True)

            if args.regression:
                url = scheduler["environment"]["DATABASE_URL"]
                for suite in ("tests/backend/scheduler", "tests/backend"):
                    print(f"RUN {suite} (scheduler stopped; same disposable DB)", flush=True)
                    run(*compose, "run", "--rm", "--no-deps", "--workdir", "/workspace",
                        "--volume", f"{REPO}:/workspace:ro", "-e", f"TEST_DATABASE_URL={url}",
                        "-e", "PYTHONDONTWRITEBYTECODE=1", "migrate", "python", "-m", "pytest",
                        suite, "-q", "-p", "no:cacheprovider", "-rs", "--tb=short", timeout=1200, stream=True)
            print("PASS scheduler Compose verification", flush=True)
        finally:
            if started:
                # The random project was checked absent before up; this deletes only resources created above.
                run(*compose, "down", "--volumes", "--remove-orphans")
                print(f"CLEANED disposable project {project}", flush=True)


if __name__ == "__main__":
    main()
