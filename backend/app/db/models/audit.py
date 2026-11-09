"""감사 세션 · 감사 요청 · Action Item · 부서 배정."""

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_check
from app.db.enums import ActionItemSource, ActionItemStatus, AuditSessionStatus
from app.db.models._common import created_at, updated_at, uuid_pk


class AuditSession(Base):
    """contracts §8: id, status. 시작 방식은 TBD."""

    __tablename__ = "audit_sessions"
    __table_args__ = (enum_check("status", AuditSessionStatus),)

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)  # 예: AUD-2026-01
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    audit_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AuditSessionStatus.ACTIVE.value
    )
    closed_by: Mapped[str | None] = mapped_column(String(64))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class AuditRequest(Base):
    """contracts §8: id, audit_session_id."""

    __tablename__ = "audit_requests"

    id: Mapped[uuid.UUID] = uuid_pk()
    audit_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_sessions.id"), nullable=False, index=True
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)  # 감사관 요청 원문
    received_by: Mapped[str | None] = mapped_column(String(64))
    received_at: Mapped[datetime] = created_at()


class ActionItem(Base):
    """contracts §3.1 공통 표현. 상태 전이 규칙은 상태 머신(신예림)에서 다룹니다."""

    __tablename__ = "action_items"
    __table_args__ = (
        enum_check("status", ActionItemStatus),
        enum_check("source", ActionItemSource),
        # 자기 검토 금지 (contracts §3.1)
        CheckConstraint(
            "assignee_id IS NULL OR reviewer_id IS NULL OR assignee_id <> reviewer_id", name="no_self_review"
        ),
        # ASSIGNED부터 담당자·책임자 필수 (contracts §3.1, 배정 로직 #81 이후 추가)
        CheckConstraint(
            "status IN ('DRAFT', 'CONFIRMED') OR (assignee_id IS NOT NULL AND reviewer_id IS NOT NULL)",
            name="assignee_required_after_confirm",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    audit_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_sessions.id"), nullable=False, index=True
    )
    audit_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_requests.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_type_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ActionItemStatus.DRAFT.value
    )
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    # 검증·검색 범위 (contracts §3.1). NULL의 의미는 상태에 따라 다름:
    # DRAFT = 미확인, CONFIRMED 이후 = 제한 없음(사용자가 확인 단계에서 명시함, 상태 머신이 검사)
    product_code: Mapped[str | None] = mapped_column(String(32))
    lot_code: Mapped[str | None] = mapped_column(String(32))
    change_number: Mapped[str | None] = mapped_column(String(32))
    # 담당자·책임자 (contracts §3.1). 배정할 때 등록표 값을 그대로 저장 → 등록표가 바뀌어도 자동으로 바뀌지 않음
    assignee_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("people.person_id"), index=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("people.person_id"), index=True)
    # 낙관적 잠금: 동시에 두 사람이 고치면 나중 저장이 실패합니다 (StaleDataError)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 지금 상태로 바뀐 시각 (contracts §3.1). 만들 때는 생성 시각, 이후에는 상태 머신만 갱신
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __mapper_args__ = {"version_id_col": row_version}


class DepartmentAssignment(Base):
    """contracts §8: action_item_id, department_code. 부서 코드 목록은 마스터 데이터(수환)."""

    __tablename__ = "department_assignments"

    action_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("action_items.id"), primary_key=True
    )
    department_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    rule_id: Mapped[str | None] = mapped_column(String(64))  # 적용한 매핑 규칙 (QA fallback 포함)
    assigned_at: Mapped[datetime] = created_at()
