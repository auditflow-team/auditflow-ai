"""시연 인원과 기본 담당자 표 — 시드 데이터 (내용: 유수환).

contracts §3.1, docs/proposal-people-registry.md §6. 이름은 모두 합성입니다.
- DB에 넣는 일은 scripts/seed_people.py가 합니다. 이 모듈은 DB 없이 읽을 수 있게 순수 데이터 + 검사만 둡니다
  (테스트 전용 people 시드로도 그대로 쓸 수 있음).
- MVP 범위(2026-11-06): 관리자 인원 등록 API와 ADMIN 사용은 향후 고도화 → admin-1은 넣지 않습니다.
  인원을 바꾸려면 이 파일을 고치고 시드를 다시 돌립니다 (person_id 기준 덮어쓰기).
- 역할 구성: 문서 승인은 책임자(REVIEWER)·QA 최종(QA)이, 배정·일정 관리는 승인 권한이 없는 lead-1이 맡습니다.
  QA 최종 검토자는 그 건의 담당자·책임자와 다른 사람이어야 합니다 (책임자 qa-1 → QA 최종 head-1).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.db.enums import Role
from app.master_data import DEPARTMENT_RULES, DEPARTMENTS, EVIDENCE_TYPES


@dataclass(frozen=True)
class DemoPerson:
    person_id: str  # = actor_id
    name: str
    department_code: str
    roles: tuple[str, ...]
    reviewer_id: str | None = None  # 이 사람이 담당자일 때의 책임자
    backup_id: str | None = None


# 책임자(참조되는 사람)를 먼저 둡니다. DB가 reviewer_id·backup_id로 등록된 사람만 받기 때문입니다.
DEMO_PEOPLE: tuple[DemoPerson, ...] = (
    DemoPerson("head-1", "최현우", "QA", ("QA_HEAD", "REVIEWER", "QA")),
    DemoPerson("qa-1", "이서연", "QA", ("REVIEWER", "QA"), reviewer_id="head-1"),
    DemoPerson("prd-2", "오수아", "PRODUCTION", ("REVIEWER",)),
    DemoPerson("qa-2", "박민준", "QA", ("ASSIGNEE",), reviewer_id="qa-1"),
    DemoPerson("val-1", "김도윤", "VALIDATION", ("ASSIGNEE",), reviewer_id="qa-1"),
    DemoPerson("val-2", "정하은", "VALIDATION", ("ASSIGNEE",), reviewer_id="qa-1"),
    DemoPerson("prd-1", "한지호", "PRODUCTION", ("ASSIGNEE",), reviewer_id="prd-2"),
    DemoPerson("scribe-1", "윤재민", "QA", ("SCRIBE",)),
    DemoPerson("lead-1", "서지우", "QA", ("BACK_ROOM_LEAD", "SCHEDULER")),
)

# 부서별 기본 담당자 → 증빙 코드마다 기본 담당자 1명 (부서는 master_data 부서 매핑과 같게)
DEFAULT_ASSIGNEE_BY_DEPARTMENT: Mapping[str, str] = {"QA": "qa-2", "VALIDATION": "val-1", "PRODUCTION": "prd-1"}
DEMO_DEFAULT_ASSIGNEES: Mapping[str, str] = {
    code: DEFAULT_ASSIGNEE_BY_DEPARTMENT[DEPARTMENT_RULES[code]] for code in EVIDENCE_TYPES
}


class DemoPeopleError(ValueError):
    """시드 데이터가 계약·DB 제약과 맞지 않음. 넣기 전에 멈춥니다 (fail-closed)."""


def validate(people: Iterable[DemoPerson] = DEMO_PEOPLE, defaults: Mapping[str, str] = DEMO_DEFAULT_ASSIGNEES) -> None:
    """DB에 넣기 전에 계약 규칙을 확인합니다. 문제가 있으면 모두 모아 DemoPeopleError로 냅니다."""
    people = list(people)
    errors: list[str] = []
    seen: dict[str, DemoPerson] = {}
    roles_allowed = {r.value for r in Role}

    for p in people:
        if p.person_id in seen:
            errors.append(f"{p.person_id}: person_id 중복")
        if not p.roles:
            errors.append(f"{p.person_id}: 역할이 없음")
        if unknown := set(p.roles) - roles_allowed:
            errors.append(f"{p.person_id}: 계약(§1)에 없는 역할 {sorted(unknown)}")
        if p.department_code not in DEPARTMENTS:
            errors.append(f"{p.person_id}: 모르는 부서 {p.department_code!r}")
        for field in ("reviewer_id", "backup_id"):
            ref = getattr(p, field)
            if ref is None:
                continue
            if ref == p.person_id:
                errors.append(f"{p.person_id}: {field}가 본인")
            elif ref not in seen:  # 앞에 없으면 DB FK에 걸림 (없는 사람이거나 순서가 뒤)
                errors.append(f"{p.person_id}: {field}={ref}가 앞에 등록되지 않음")
        if p.reviewer_id in seen and "REVIEWER" not in seen[p.reviewer_id].roles:
            errors.append(f"{p.person_id}: 책임자 {p.reviewer_id}에게 REVIEWER 역할이 없음")
        if "ASSIGNEE" in p.roles and p.reviewer_id is None:
            errors.append(f"{p.person_id}: 담당자(ASSIGNEE)인데 책임자가 없음")
        seen[p.person_id] = p

    # 새 검토 흐름: 담당자마다 QA 최종 검토를 맡을 수 있는 다른 사람(QA 역할, 담당자·책임자 아님)이 있어야 함
    qa_people = {pid for pid, p in seen.items() if "QA" in p.roles}
    for pid, p in seen.items():
        if "ASSIGNEE" in p.roles and not (qa_people - {pid, p.reviewer_id}):
            errors.append(f"{pid}: 담당자·책임자와 다른 QA 최종 검토자가 없음")

    if missing := set(EVIDENCE_TYPES) - set(defaults):
        errors.append(f"기본 담당자가 없는 증빙 코드 {sorted(missing)}")
    if unknown := set(defaults) - set(EVIDENCE_TYPES):
        errors.append(f"마스터 데이터에 없는 증빙 코드 {sorted(unknown)}")
    for code, pid in defaults.items():
        p = seen.get(pid)
        if p is None:
            errors.append(f"{code}: 기본 담당자 {pid}가 등록되지 않음")
            continue
        if "ASSIGNEE" not in p.roles:
            errors.append(f"{code}: 기본 담당자 {pid}에게 ASSIGNEE 역할이 없음")
        if code in DEPARTMENT_RULES and p.department_code != DEPARTMENT_RULES[code]:
            errors.append(f"{code}: 기본 담당자 {pid}의 부서({p.department_code})가 매핑 부서({DEPARTMENT_RULES[code]})와 다름")

    if errors:
        raise DemoPeopleError("시연 인원 시드 데이터 오류:\n- " + "\n- ".join(errors))
