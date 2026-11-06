"""인원 등록표와 기본 담당자 표 (contracts §3.1, docs/proposal-people-registry.md, 2026-11-06 합의).

내용(시연 인원)과 관리자 API는 유수환, 테이블은 신예림이 관리합니다.
- 삭제하지 않고 active=False로 비활성화만 합니다.
- 등록표가 바뀌어도 이미 배정된 Action Item의 assignee_id·reviewer_id는 바뀌지 않습니다 (배정 시 값 저장).
"""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, true
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.enums import Role
from app.db.models._common import created_at, updated_at

_ROLE_VALUES = ", ".join(f"'{r.value}'" for r in Role)


class Person(Base):
    """contracts §8 Person: person_id(= actor_id), name, department_code, roles, reviewer_id, backup_id, active, row_version."""

    __tablename__ = "people"
    __table_args__ = (
        # 역할 값은 contracts §1 목록만, 최소 1개
        CheckConstraint(
            f"cardinality(roles) >= 1 AND roles <@ ARRAY[{_ROLE_VALUES}]::varchar[]", name="roles_allowed"
        ),
        CheckConstraint("reviewer_id IS NULL OR reviewer_id <> person_id", name="reviewer_not_self"),
    )

    person_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # 부서 코드 목록은 마스터 데이터(유수환)가 관리 → CHECK 없음 (documents.evidence_type_code와 같은 이유)
    department_code: Mapped[str] = mapped_column(String(32), nullable=False)
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(32)), nullable=False)
    reviewer_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("people.person_id"))
    backup_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("people.person_id"))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    # 관리자 API 동시 수정 방지: 다르면 409 ROW_VERSION_CONFLICT (유수환)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __mapper_args__ = {"version_id_col": row_version}


class DefaultAssignee(Base):
    """contracts §8 DefaultAssignee: 증빙 코드 → 기본 담당자 1명. ADMIN만 수정 (관리자 API, 유수환)."""

    __tablename__ = "default_assignees"

    # 증빙 코드 목록은 마스터 데이터(유수환) → CHECK 없음
    evidence_type_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    person_id: Mapped[str] = mapped_column(String(64), ForeignKey("people.person_id"), nullable=False)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()
