"""공통 요청 주체 확인 (app.governance.actor_check) DB 테스트."""

import pytest
from sqlalchemy.orm import Session

from app.db.models import Person
from app.governance.actor_check import ActorRejected, ensure_document_access, verify_actor
from app.governance.audit_trail import ActorContext


@pytest.fixture
def engine(migrated_db):
    with Session(migrated_db) as s, s.begin():
        s.add(Person(person_id="head-1", name="책임자", department_code="QA", roles=["QA_HEAD", "REVIEWER", "QA"]))
        s.flush()
        s.add_all([
            Person(person_id="val-1", name="담당", department_code="VALIDATION", roles=["ASSIGNEE"], reviewer_id="head-1"),
            Person(person_id="old-1", name="퇴사", department_code="QA", roles=["ASSIGNEE"], active=False),
            Person(person_id="admin-1", name="관리자", department_code="QA", roles=["ADMIN"]),
        ])  # fmt: skip
    return migrated_db


def _verify(engine, actor_id, role, dept=None):
    with Session(engine) as s:
        return verify_actor(s, ActorContext(actor_id, role, dept))


def test_registered_active_person_with_registered_role_passes(engine):
    assert _verify(engine, "val-1", "ASSIGNEE").person_id == "val-1"
    for role in ("QA_HEAD", "REVIEWER", "QA"):  # 여러 역할 중 지금 행동하는 1개
        assert _verify(engine, "head-1", role).person_id == "head-1"


def test_department_comes_from_registry_not_header(engine):
    assert _verify(engine, "val-1", "ASSIGNEE", dept="QA").department_code == "VALIDATION"


@pytest.mark.parametrize(
    ("actor_id", "role", "reason"),
    [
        ("nobody", "ASSIGNEE", "NOT_REGISTERED"),
        ("", "ASSIGNEE", "NOT_REGISTERED"),
        ("old-1", "ASSIGNEE", "INACTIVE"),
        ("val-1", "QA", "ROLE_NOT_REGISTERED"),  # 등록 역할이 아닌 역할로 행동
        ("val-1", "TBD", "UNKNOWN_ROLE"),
        ("val-1", "DEPARTMENT_OWNER", "UNKNOWN_ROLE"),
        ("admin-1", "assignee", "UNKNOWN_ROLE"),  # 대소문자 다르면 다른 값
    ],
)
def test_rejections_are_fail_closed(engine, actor_id, role, reason):
    with pytest.raises(ActorRejected) as exc:
        _verify(engine, actor_id, role)
    assert exc.value.reason == reason


def test_admin_has_no_document_access_but_others_do():
    with pytest.raises(ActorRejected) as exc:
        ensure_document_access(ActorContext("admin-1", "ADMIN", None))
    assert exc.value.reason == "NO_DOCUMENT_ACCESS"
    for role in ("ASSIGNEE", "REVIEWER", "QA", "QA_HEAD", "SCRIBE", "BACK_ROOM_LEAD", "SCHEDULER"):
        ensure_document_access(ActorContext("x", role, None))  # MVP: ADMIN 외 역할 제한 없음 (유수환 제안)
