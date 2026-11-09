"""인원 조회 API — 읽기 전용 (담당: 유수환). contracts §3 "인원 조회", ADR-011 보완 (2026-11-09).

화면이 담당자·책임자 ID를 이름으로 바꾸고, 담당자 변경 창에서 고를 사람 목록을 보여 주는 데 씁니다.
- **읽기만 합니다.** 등록·수정·비활성화(관리자 API)는 ADR-011대로 향후 고도화입니다. MVP 인원은 시드 스크립트로만 바꿉니다.
- 응답에는 화면에 필요한 칸만 넣습니다 (backup_id·row_version·시각은 넣지 않음).
- 실제로 바꿀 수 있는지는 담당자 변경 API가 다시 확인합니다. 이 목록은 선택지를 보여 주는 용도입니다.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.db.enums import Role
from app.db.models import Person
from app.governance.audit_trail import ActorContext

router = APIRouter(route_class=TransactionalRoute, tags=["people (유수환, 읽기 전용)"])

MAX_LIMIT = 200


def person_out(p: Person) -> dict:
    return {
        "person_id": p.person_id,
        "name": p.name,
        "department_code": p.department_code,
        "roles": list(p.roles),
        "reviewer_id": p.reviewer_id,
        "active": p.active,
    }


@router.get("/people")
def list_people(
    department_code: str | None = Query(default=None, max_length=32),
    role: Role | None = None,
    active: bool | None = None,
    limit: int = Query(default=50, ge=1, le=MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
):
    """contracts §2 목록 응답. 거르기: 부서, 역할(그 역할이 있는 사람), 활성 여부(비우면 모두 — 비활성 담당자 이름 표시용)."""
    cond = []
    if department_code is not None:
        cond.append(Person.department_code == department_code)
    if role is not None:
        cond.append(Person.roles.any(role.value))
    if active is not None:
        cond.append(Person.active.is_(active))
    total = db.scalar(select(func.count()).select_from(Person).where(*cond))
    rows = db.scalars(select(Person).where(*cond).order_by(Person.department_code, Person.person_id).limit(limit).offset(offset))
    return {"items": [person_out(p) for p in rows], "total": total, "limit": limit, "offset": offset}
