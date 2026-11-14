"""감사 세션 · 감사 요청 · Action Item · 부서 배정."""

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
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
    # 요청한 감사관 (contracts §3.1). 필수 — API(유수환) 검사 → 테스트 정리 → NOT NULL (마이그레이션 8a3f2c6d1e57)
    auditor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("auditors.auditor_id"), nullable=False, index=True)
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
        # 화면 번호 A-01 (contracts §3.1): 세션 안에서 유일, 형식 '대문자-두 자리 이상 숫자'
        UniqueConstraint("audit_session_id", "display_no", name="uq_action_items_session_display_no"),
        CheckConstraint("display_no IS NULL OR display_no ~ '^[A-Z]-[0-9]{2,}$'", name="display_no_format"),
        # 건별 QA 승인 (2026-11-14, ADR-018 후속): 승인자·시각은 함께, 그리고 감사 대기(AUDIT_READY)일 때만 값이 있음
        CheckConstraint("(qa_approved_by IS NULL) = (qa_approved_at IS NULL)", name="qa_approval_both_or_none"),
        CheckConstraint("qa_approved_at IS NULL OR status = 'AUDIT_READY'", name="qa_approval_only_audit_ready"),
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
    # 자동 검색 입력이 되는 독립 요청 문장 (contracts §3.1 PROPOSED, 마이그레이션 61f1299135a9, 신예림 검토 완료 2026-11-13).
    # v2 추출 직후 app.action_items.request_text가 채움(못 정하면 NULL). 기존 행·수동 추가는 NULL. NULL이면 자동 검색을 하지 않습니다.
    request_text: Mapped[str | None] = mapped_column(Text)
    # 담당자·책임자 (contracts §3.1). 배정할 때 등록표 값을 그대로 저장 → 등록표가 바뀌어도 자동으로 바뀌지 않음
    assignee_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("people.person_id"), index=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("people.person_id"), index=True)
    # 서버가 만들 때 붙이는 번호 (app.db.display_no.next_display_no). 만든 뒤 바뀌지 않음. 기존 행은 NULL
    display_no: Mapped[str | None] = mapped_column(String(16))
    # 낙관적 잠금: 동시에 두 사람이 고치면 나중 저장이 실패합니다 (StaleDataError)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 지금 상태로 바뀐 시각 (contracts §3.1). 만들 때는 생성 시각, 이후에는 상태 머신만 갱신
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # 이 건에 QA가 직접 승인한 기록 (qa_check.decide_qa만 씀, AUDIT_READY를 떠나면 상태 머신이 비움)
    qa_approved_by: Mapped[str | None] = mapped_column(String(64))
    qa_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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


class Auditor(Base):
    """감사관 명단 (contracts §3.1, #90 합의). 세션마다 등록하는 외부인이며 시스템 사용자(people)가 아닙니다."""

    __tablename__ = "auditors"
    __table_args__ = (
        UniqueConstraint("audit_session_id", "code", name="uq_auditors_session_code"),  # code는 세션 안에서만 고유
        CheckConstraint("code ~ '^[A-Z]$'", name="code_format"),
        CheckConstraint("last_seq >= 0", name="last_seq_non_negative"),
    )

    auditor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)  # 전체에서 고유
    audit_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_sessions.id"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(1), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # 가상 인물
    # 이 감사관에게 마지막으로 준 Action Item 순번. 번호를 다시 쓰지 않으려고 저장 (지워진 Action Item 번호도 건너뜀)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = created_at()
