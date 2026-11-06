"""시연 인원(people)과 기본 담당자 표(default_assignees)를 DB에 넣습니다. (담당: 유수환)

사용법 (backend/ 폴더에서, 마이그레이션 후):
    DATABASE_URL=... python -m scripts.seed_people [--deactivate-missing]

- 데이터는 app/demo_people.py에 있습니다. 넣기 전에 validate()로 검사하고, 맞지 않으면 아무것도 넣지 않습니다.
- person_id(기본 담당자는 evidence_type_code) 기준 덮어쓰기라 여러 번 돌려도 결과가 같습니다.
  바뀐 칸이 없으면 쓰지 않으므로 row_version도 그대로입니다.
- 사람을 지우지 않습니다. --deactivate-missing을 주면 시드에 없는 사람을 active=false로 바꿉니다 (기본은 그대로 둠).
- 시드는 업무 이벤트가 아니라 시연 준비라서 Audit Trail에 기록하지 않습니다 (관리자 API는 향후 고도화).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DefaultAssignee, Person
from app.db.session import get_engine
from app.demo_people import DEMO_DEFAULT_ASSIGNEES, DEMO_PEOPLE, DemoPeopleError, DemoPerson, validate

_PERSON_FIELDS = ("name", "department_code", "roles", "reviewer_id", "backup_id", "active")


@dataclass
class SeedSummary:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deactivated: int = 0
    defaults_written: int = 0


def seed_people(
    session: Session,
    people: Iterable[DemoPerson] = DEMO_PEOPLE,
    defaults: Mapping[str, str] = DEMO_DEFAULT_ASSIGNEES,
    *,
    deactivate_missing: bool = False,
) -> SeedSummary:
    """session 안에서 upsert만 합니다. commit은 호출자가 합니다 (테스트에서 재사용)."""
    people = list(people)
    validate(people, defaults)
    summary = SeedSummary()

    for p in people:  # demo_people 순서 = 책임자 먼저 (FK)
        want = {"name": p.name, "department_code": p.department_code, "roles": list(p.roles),
                "reviewer_id": p.reviewer_id, "backup_id": p.backup_id, "active": True}  # fmt: skip
        row = session.get(Person, p.person_id)
        if row is None:
            session.add(Person(person_id=p.person_id, **want))
            summary.created += 1
        elif any(getattr(row, f) != want[f] for f in _PERSON_FIELDS):
            for f in _PERSON_FIELDS:
                setattr(row, f, want[f])
            summary.updated += 1
        else:
            summary.unchanged += 1
        session.flush()  # 다음 사람이 이 사람을 reviewer_id로 참조할 수 있게

    if deactivate_missing:
        ids = {p.person_id for p in people}
        for row in session.scalars(select(Person).where(Person.active.is_(True))):
            if row.person_id not in ids:
                row.active = False
                summary.deactivated += 1

    for code, pid in defaults.items():
        row = session.get(DefaultAssignee, code)
        if row is None:
            session.add(DefaultAssignee(evidence_type_code=code, person_id=pid))
            summary.defaults_written += 1
        elif row.person_id != pid:
            row.person_id = pid
            summary.defaults_written += 1
    session.flush()
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--deactivate-missing", action="store_true", help="시드에 없는 사람을 active=false로 바꿈")
    args = parser.parse_args(argv)
    try:
        with Session(get_engine()) as session, session.begin():
            s = seed_people(session, deactivate_missing=args.deactivate_missing)
    except DemoPeopleError as exc:
        print(f"[seed 실패] {exc}", file=sys.stderr)
        return 1
    print(
        f"[seed 완료] people 추가 {s.created} · 수정 {s.updated} · 그대로 {s.unchanged}"
        + (f" · 비활성화 {s.deactivated}" if args.deactivate_missing else "")
        + f" / 기본 담당자 반영 {s.defaults_written}건 (전체 {len(DEMO_DEFAULT_ASSIGNEES)}개 코드)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
