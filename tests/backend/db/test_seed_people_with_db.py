"""시연 인원 시드를 실제 DB에 넣는 테스트 (담당: 유수환). DB 제약·공통 확인 함수와 맞는지 봅니다."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import DefaultAssignee, Person
from app.demo_people import DEMO_DEFAULT_ASSIGNEES, DEMO_PEOPLE
from app.governance.actor_check import ActorRejected, verify_actor
from app.governance.audit_trail import ActorContext
from scripts.seed_people import seed_people


def _seed(engine, **kw):
    with Session(engine) as s, s.begin():
        return seed_people(s, **kw)


def test_seed_inserts_people_and_defaults(migrated_db):
    summary = _seed(migrated_db)
    assert (summary.created, summary.updated, summary.unchanged) == (len(DEMO_PEOPLE), 0, 0)
    assert summary.defaults_written == len(DEMO_DEFAULT_ASSIGNEES)
    with Session(migrated_db) as s:
        assert s.scalar(select(func.count()).select_from(Person)) == 9
        assert s.scalar(select(func.count()).select_from(DefaultAssignee)) == 12
        val1 = s.get(Person, "val-1")
        assert (val1.reviewer_id, val1.roles, val1.active, val1.row_version) == ("qa-1", ["ASSIGNEE"], True, 1)
        assert s.get(DefaultAssignee, "VALIDATION").person_id == "val-1"


def test_seed_twice_gives_same_result_without_touching_row_version(migrated_db):
    _seed(migrated_db)
    again = _seed(migrated_db)
    assert (again.created, again.updated, again.unchanged, again.defaults_written) == (0, 0, 9, 0)
    with Session(migrated_db) as s:
        assert {p.row_version for p in s.scalars(select(Person))} == {1}


def test_seed_restores_changed_values(migrated_db):
    _seed(migrated_db)
    with Session(migrated_db) as s, s.begin():
        s.get(Person, "val-2").active = False
        s.get(DefaultAssignee, "SOP").person_id = "val-1"
    again = _seed(migrated_db)
    assert (again.updated, again.defaults_written) == (1, 1)
    with Session(migrated_db) as s:
        assert s.get(Person, "val-2").active is True
        assert s.get(DefaultAssignee, "SOP").person_id == "qa-2"


def test_people_outside_seed_are_kept_unless_asked(migrated_db):
    with Session(migrated_db) as s, s.begin():
        s.add(Person(person_id="tester", name="tester", department_code="QA", roles=["ASSIGNEE"]))
    _seed(migrated_db)
    with Session(migrated_db) as s:
        assert s.get(Person, "tester").active is True  # 다른 테스트용 사람은 그대로
    assert _seed(migrated_db, deactivate_missing=True).deactivated == 1
    with Session(migrated_db) as s:
        assert s.get(Person, "tester").active is False  # 삭제하지 않고 비활성화


@pytest.mark.parametrize(
    ("actor_id", "role"),
    [("scribe-1", "SCRIBE"), ("val-1", "ASSIGNEE"), ("qa-1", "REVIEWER"), ("head-1", "QA"),
     ("lead-1", "BACK_ROOM_LEAD"), ("lead-1", "SCHEDULER"), ("head-1", "QA_HEAD")],
)  # fmt: skip
def test_role_switcher_choices_pass_actor_check(migrated_db, actor_id, role):
    """역할 전환 UI 선택지(2026-11-06 합의)가 공통 확인 함수를 통과해야 함."""
    _seed(migrated_db)
    with Session(migrated_db) as s:
        assert verify_actor(s, ActorContext(actor_id, role, None)).person_id == actor_id


@pytest.mark.parametrize(("actor_id", "role"), [("val-1", "QA"), ("qa-2", "QA"), ("lead-1", "REVIEWER"), ("admin-1", "ADMIN")])
def test_wrong_role_or_unregistered_is_rejected(migrated_db, actor_id, role):
    _seed(migrated_db)
    with Session(migrated_db) as s, pytest.raises(ActorRejected):
        verify_actor(s, ActorContext(actor_id, role, None))
