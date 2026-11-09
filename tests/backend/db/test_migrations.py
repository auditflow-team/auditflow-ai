"""마이그레이션과 DB 제약조건 테스트."""

import uuid

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession
from support_people import test_auditor

EXPECTED_TABLES = {
    "audit_sessions",
    "audit_requests",
    "action_items",
    "department_assignments",
    "documents",
    "evidence_selections",
    "error_tickets",
    "release_approvals",
    "audit_events",
    "document_pages",
    "document_chunks",
}


def test_upgrade_creates_all_tables(migrated_db):
    tables = set(inspect(migrated_db).get_table_names())
    assert EXPECTED_TABLES <= tables


def test_models_match_migration(migrated_db, alembic_config):
    # 모델을 고치고 마이그레이션을 안 만들면 여기서 실패합니다
    command.check(alembic_config)


def test_downgrade_removes_everything(migrated_db, alembic_config):
    command.downgrade(alembic_config, "base")
    left = set(inspect(migrated_db).get_table_names()) - {"alembic_version"}
    assert left == set()
    command.upgrade(alembic_config, "head")  # 픽스처 정리 단계를 위해 되돌려 둠


def _new_session_with_item(engine) -> tuple[uuid.UUID, uuid.UUID]:
    with Session(engine) as s:
        sess = AuditSession(code="AUD-TEST", title="테스트 감사", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 Validation 자료 주세요")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sess.id,
            audit_request_id=req.id,
            title="Validation Report 제출",
            source="LLM",
            evidence_type_codes=["VALIDATION_REPORT"],
        )
        s.add(item)
        s.commit()
        return sess.id, item.id


def test_status_outside_allowed_values_is_rejected(migrated_db):
    _, item_id = _new_session_with_item(migrated_db)
    with pytest.raises(IntegrityError):
        with migrated_db.begin() as conn:
            conn.execute(
                text("UPDATE action_items SET status = 'DONE' WHERE id = :id"), {"id": item_id}
            )


def test_optimistic_lock_rejects_stale_update(migrated_db):
    _, item_id = _new_session_with_item(migrated_db)
    with Session(migrated_db) as first, Session(migrated_db) as second:
        a = first.get(ActionItem, item_id)
        b = second.get(ActionItem, item_id)
        a.title = "먼저 저장"
        first.commit()
        b.title = "나중 저장 (옛 버전 기준)"
        with pytest.raises(StaleDataError):
            second.commit()


def test_audit_events_are_append_only(migrated_db):
    with Session(migrated_db) as s:
        event = AuditEvent(
            event_type="AUDIT_REQUEST_CREATED",
            actor_id="demo-user",
            actor_role="FRONT_ROOM",
            entity_type="audit_request",
            entity_id="x",
            payload={"note": "test"},
        )
        s.add(event)
        s.commit()
        event_id = event.id

    for sql in (
        "UPDATE audit_events SET actor_id = 'someone-else' WHERE id = :id",
        "DELETE FROM audit_events WHERE id = :id",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            with migrated_db.begin() as conn:
                conn.execute(text(sql), {"id": event_id})

    with pytest.raises(DBAPIError, match="append-only"):
        with migrated_db.begin() as conn:
            conn.execute(text("TRUNCATE audit_events"))


def test_release_approval_cannot_be_deleted_but_can_be_revoked(migrated_db):
    session_id, _ = _new_session_with_item(migrated_db)
    doc_id = uuid.uuid4()
    with migrated_db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO documents (id, doc_key, document_number, version, sha256, title, "
                "document_type, approval_status, owner_department, disclosure_class, raw_metadata) "
                "VALUES (:id, 'DOC-T1', 'VR-T1', 'v1.0', :sha, '테스트 문서', 'Validation', "
                "'APPROVED', 'QA', 'AUDIT_DISCLOSABLE', '{}')"
            ),
            {"id": doc_id, "sha": "a" * 64},
        )
        approval_id = conn.execute(
            text(
                "INSERT INTO release_approvals (id, audit_session_id, document_id, document_version, "
                "document_sha256, status, approved_by) VALUES (gen_random_uuid(), :sid, :did, "
                "'v1.0', :sha, 'ACTIVE', 'qa-1') RETURNING id"
            ),
            {"sid": session_id, "did": doc_id, "sha": "a" * 64},
        ).scalar_one()

    with pytest.raises(DBAPIError, match="cannot be deleted"):
        with migrated_db.begin() as conn:
            conn.execute(text("DELETE FROM release_approvals WHERE id = :id"), {"id": approval_id})

    with migrated_db.begin() as conn:
        conn.execute(
            text(
                "UPDATE release_approvals SET status = 'REVOKED', revoked_by = 'qa-1', "
                "revoked_at = now() WHERE id = :id"
            ),
            {"id": approval_id},
        )
        status = conn.execute(
            text("SELECT status FROM release_approvals WHERE id = :id"), {"id": approval_id}
        ).scalar_one()
    assert status == "REVOKED"
