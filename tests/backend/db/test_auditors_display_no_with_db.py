"""감사관 명단·감사 요청 auditor_id·Action Item 화면 번호 (contracts §3.1, #90) DB 테스트."""

import threading
import uuid

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.db.display_no import UnknownAuditor, format_display_no, next_display_no
from app.db.models import ActionItem, AuditRequest, AuditSession, Auditor
from support_people import test_auditor


def _session(engine) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        return sess.id


def _auditor(engine, sid, code="A") -> uuid.UUID:
    with Session(engine) as s, s.begin():
        a = Auditor(audit_session_id=sid, code=code, name=f"감사관 {code}")
        s.add(a)
        s.flush()
        return a.auditor_id


def _next(engine, auditor_id) -> str:
    with Session(engine) as s, s.begin():
        return next_display_no(s, auditor_id)


def test_numbers_are_per_auditor_and_formatted(migrated_db):
    sid = _session(migrated_db)
    a, b = _auditor(migrated_db, sid, "A"), _auditor(migrated_db, sid, "B")
    assert [_next(migrated_db, a) for _ in range(3)] == ["A-01", "A-02", "A-03"]
    assert _next(migrated_db, b) == "B-01"
    assert (format_display_no("A", 9), format_display_no("A", 99), format_display_no("A", 100)) == ("A-09", "A-99", "A-100")


def test_numbers_are_not_reused_after_delete(migrated_db):
    sid = _session(migrated_db)
    a = _auditor(migrated_db, sid)
    with Session(migrated_db) as s, s.begin():
        req = AuditRequest(audit_session_id=sid, raw_text="요청", auditor_id=a)
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sid, audit_request_id=req.id, title="t", source="LLM",
                          display_no=next_display_no(s, a))  # fmt: skip
        s.add(item)
        s.flush()
        assert item.display_no == "A-01"
        s.delete(item)
    assert _next(migrated_db, a) == "A-02"  # 지워진 A-01을 다시 쓰지 않음


def test_concurrent_numbering_does_not_collide(migrated_db):
    # 첫 트랜잭션이 감사관 행을 잠근 동안 두 번째는 기다렸다가 다음 번호를 받음 (SELECT ... FOR UPDATE)
    sid = _session(migrated_db)
    a = _auditor(migrated_db, sid)
    got, first_locked, release = [], threading.Event(), threading.Event()

    def first():
        with Session(migrated_db) as s, s.begin():
            got.append(next_display_no(s, a))
            first_locked.set()
            release.wait(5)

    t = threading.Thread(target=first)
    t.start()
    first_locked.wait(5)
    second = threading.Thread(target=lambda: got.append(_next(migrated_db, a)))
    second.start()
    second.join(0.5)
    assert second.is_alive()  # 잠금 때문에 기다리는 중
    release.set()
    t.join(5)
    second.join(5)
    assert sorted(got) == ["A-01", "A-02"]


def test_unknown_auditor(migrated_db):
    with Session(migrated_db) as s, pytest.raises(UnknownAuditor):
        next_display_no(s, uuid.uuid4())


@pytest.mark.parametrize("code", ["a", "1", ""])
def test_auditor_code_is_one_uppercase_letter(migrated_db, code):
    sid = _session(migrated_db)
    with pytest.raises(IntegrityError, match="ck_auditors_code_format"):
        _auditor(migrated_db, sid, code)


def test_auditor_code_longer_than_one_letter_is_rejected_by_length(migrated_db):
    sid = _session(migrated_db)
    with pytest.raises(DataError, match="character varying\\(1\\)"):
        _auditor(migrated_db, sid, "AB")


def test_code_unique_within_session_only(migrated_db):
    sid, other = _session(migrated_db), _session(migrated_db)
    _auditor(migrated_db, sid, "A")
    _auditor(migrated_db, other, "A")  # 다른 세션이면 같은 code 가능
    with pytest.raises(IntegrityError, match="uq_auditors_session_code"):
        _auditor(migrated_db, sid, "A")


def _item(engine, sid, display_no):
    with Session(engine) as s, s.begin():
        req = AuditRequest(audit_session_id=sid, auditor_id=test_auditor(s, sid), raw_text="요청")
        s.add(req)
        s.flush()
        s.add(ActionItem(audit_session_id=sid, audit_request_id=req.id, title="t", source="LLM", display_no=display_no))


def test_display_no_unique_within_session_and_formatted(migrated_db):
    sid, other = _session(migrated_db), _session(migrated_db)
    _item(migrated_db, sid, "A-01")
    _item(migrated_db, other, "A-01")  # 다른 세션이면 같은 번호 가능
    _item(migrated_db, sid, None)
    _item(migrated_db, sid, None)  # 번호 없는 기존 행은 여러 개 가능
    with pytest.raises(IntegrityError, match="uq_action_items_session_display_no"):
        _item(migrated_db, sid, "A-01")
    for bad in ("AI-01", "A-1", "a-01", "A01"):
        with pytest.raises(IntegrityError, match="ck_action_items_display_no_format"):
            _item(migrated_db, sid, bad)


def test_audit_request_auditor_must_exist(migrated_db):
    sid = _session(migrated_db)
    with Session(migrated_db) as s, s.begin(), pytest.raises(IntegrityError, match="fk_audit_requests_auditor_id"):
        s.add(AuditRequest(audit_session_id=sid, raw_text="요청", auditor_id=uuid.uuid4()))
        s.flush()


def test_audit_request_needs_auditor(migrated_db):
    # contracts §3.1 순서 ③: 감사 요청은 요청한 감사관 필수 (마이그레이션 8a3f2c6d1e57)
    sid = _session(migrated_db)
    with Session(migrated_db) as s, s.begin(), pytest.raises(IntegrityError, match="auditor_id"):
        s.add(AuditRequest(audit_session_id=sid, raw_text="감사관 없는 요청"))
        s.flush()


def test_not_null_migration_stops_when_rows_lack_auditor(migrated_db, alembic_config):
    # 감사관이 빈 행이 있으면 추측해 채우지 않고 멈춤 (fail-closed)
    command.downgrade(alembic_config, "5c1d9e7a2f34")
    sid = _session(migrated_db)
    with migrated_db.begin() as conn:
        conn.execute(text("INSERT INTO audit_requests (id, audit_session_id, raw_text) VALUES (:id, :sid, '예전 요청')"),
                     {"id": uuid.uuid4(), "sid": sid})  # fmt: skip
    with pytest.raises(RuntimeError, match="감사관"):
        command.upgrade(alembic_config, "head")
    with migrated_db.begin() as conn:
        conn.execute(text("DELETE FROM audit_requests WHERE auditor_id IS NULL"))
    command.upgrade(alembic_config, "head")
