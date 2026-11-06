"""시연 인원 시드 데이터 검사 (DB 없이). 담당: 유수환."""

from dataclasses import replace

import pytest

from app.demo_people import DEMO_DEFAULT_ASSIGNEES, DEMO_PEOPLE, DemoPeopleError, DemoPerson, validate
from app.master_data import EVIDENCE_TYPES

BY_ID = {p.person_id: p for p in DEMO_PEOPLE}


def test_demo_data_passes_validation():
    validate()


def test_nine_people_without_admin():
    assert len(DEMO_PEOPLE) == 9
    assert "admin-1" not in BY_ID
    assert not any("ADMIN" in p.roles for p in DEMO_PEOPLE)  # 관리자 기능은 향후 고도화


def test_reviewers_come_before_people_who_reference_them():
    order = [p.person_id for p in DEMO_PEOPLE]
    for i, p in enumerate(DEMO_PEOPLE):
        for ref in (p.reviewer_id, p.backup_id):
            if ref:
                assert order.index(ref) < i


def test_roles_agreed_on_2026_11_06():
    # 문서 승인(책임자·QA 최종)과 배정·일정 관리는 다른 사람
    assert {"REVIEWER", "QA"} <= set(BY_ID["qa-1"].roles)
    assert "QA" in BY_ID["head-1"].roles
    assert set(BY_ID["lead-1"].roles) == {"BACK_ROOM_LEAD", "SCHEDULER"}
    # qa-2는 QA 부서 담당자 — QA 최종 검토자가 아님
    assert BY_ID["qa-2"].roles == ("ASSIGNEE",)
    # 기존 테스트가 쓰는 ID 유지
    assert {"qa-1", "val-1"} <= set(BY_ID)


def test_default_assignee_for_every_evidence_code():
    assert set(DEMO_DEFAULT_ASSIGNEES) == set(EVIDENCE_TYPES)
    assert DEMO_DEFAULT_ASSIGNEES["VALIDATION"] == "val-1"
    assert DEMO_DEFAULT_ASSIGNEES["DEVIATION"] == "qa-2"
    assert DEMO_DEFAULT_ASSIGNEES["MBR"] == "prd-1"
    assert DEMO_DEFAULT_ASSIGNEES["OTHER"] == "qa-2"  # fallback 부서 QA


def _broken(person_id: str, **change) -> list[DemoPerson]:
    return [replace(p, **change) if p.person_id == person_id else p for p in DEMO_PEOPLE]


@pytest.mark.parametrize(
    ("people", "message"),
    [
        (_broken("val-1", reviewer_id="val-1"), "reviewer_id가 본인"),
        (_broken("val-1", reviewer_id="nobody"), "앞에 등록되지 않음"),
        (_broken("val-1", reviewer_id=None), "책임자가 없음"),
        (_broken("val-1", reviewer_id="scribe-1"), "앞에 등록되지 않음"),  # 순서가 뒤
        (_broken("qa-2", reviewer_id="lead-1"), "앞에 등록되지 않음"),
        (_broken("val-1", roles=("ASSIGNEE", "SUPERUSER")), r"계약\(§1\)에 없는 역할"),
        (_broken("val-1", roles=()), "역할이 없음"),
        (_broken("val-1", department_code="SALES"), "모르는 부서"),
        (_broken("val-1", department_code="QA"), "매핑 부서"),  # VALIDATION 기본 담당자 부서 불일치
        (_broken("qa-2", roles=("SCRIBE",)), "ASSIGNEE 역할이 없음"),
        (list(DEMO_PEOPLE) + [DEMO_PEOPLE[0]], "person_id 중복"),
    ],
)
def test_validation_rejects_broken_data(people, message):
    with pytest.raises(DemoPeopleError, match=message):
        validate(people)


def test_reviewer_must_have_reviewer_role():
    people = [replace(p, roles=("QA",)) if p.person_id == "qa-1" else p for p in DEMO_PEOPLE]
    with pytest.raises(DemoPeopleError, match="REVIEWER 역할이 없음"):
        validate(people)


def test_every_assignee_has_a_separate_qa_final_reviewer():
    # head-1에서 QA를 빼면 qa-1이 책임자인 담당자(qa-2, val-1, val-2)는 다른 QA 최종 검토자가 없음
    people = [replace(p, roles=("QA_HEAD", "REVIEWER")) if p.person_id == "head-1" else p for p in DEMO_PEOPLE]
    with pytest.raises(DemoPeopleError, match="QA 최종 검토자가 없음"):
        validate(people)


@pytest.mark.parametrize(
    ("defaults", "message"),
    [
        ({k: v for k, v in DEMO_DEFAULT_ASSIGNEES.items() if k != "COA"}, "기본 담당자가 없는 증빙 코드"),
        ({**DEMO_DEFAULT_ASSIGNEES, "NEW_CODE": "qa-2"}, "마스터 데이터에 없는 증빙 코드"),
        ({**DEMO_DEFAULT_ASSIGNEES, "SOP": "nobody"}, "등록되지 않음"),
    ],
)
def test_validation_rejects_broken_defaults(defaults, message):
    with pytest.raises(DemoPeopleError, match=message):
        validate(DEMO_PEOPLE, defaults)
