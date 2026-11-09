"""증빙 선택 · Error Ticket · 공개 승인."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_check
from app.db.enums import (
    ErrorTicketStatus,
    EvidenceSelectionStatus,
    ReleaseApprovalStatus,
    RuleErrorCode,
    TicketCreatedStage,
    Severity,
)
from app.db.models._common import created_at, updated_at, uuid_pk


class EvidenceSelection(Base):
    """contracts §8: action_item_id, document(DocRef), 선택 상태.

    version·sha256은 선택 '당시' 값을 복사해 둡니다. 나중에 문서가 바뀌어도
    어떤 버전·파일을 골랐는지 남기고, Rule Engine이 등록값과 비교할 수 있게 하기 위해서입니다.
    """

    __tablename__ = "evidence_selections"
    __table_args__ = (
        UniqueConstraint("action_item_id", "document_id", name="uq_evidence_selections_item_doc"),
        enum_check("status", EvidenceSelectionStatus),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    action_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("action_items.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False
    )
    document_version: Mapped[str] = mapped_column(String(32), nullable=False)
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    exclusion_reason: Mapped[str | None] = mapped_column(Text)
    attached_manually: Mapped[bool] = mapped_column(nullable=False, default=False)
    selected_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()


class ErrorTicket(Base):
    """contracts §8: id, action_item_id, error_code, status."""

    __tablename__ = "error_tickets"
    __table_args__ = (
        enum_check("error_code", RuleErrorCode),
        enum_check("severity", Severity),
        enum_check("status", ErrorTicketStatus),
        enum_check("created_stage", TicketCreatedStage),
        # OTHER(사람이 만든 티켓)만 만든 단계·사람·사유를 가지며, OTHER면 셋 다 필수이고 BLOCKING (contracts §4.3)
        CheckConstraint("(error_code = 'OTHER') = (created_stage IS NOT NULL)", name="created_stage_only_for_other"),
        CheckConstraint(
            "error_code <> 'OTHER' OR (created_by IS NOT NULL AND btrim(created_by) <> '' AND ticket_reason IS NOT NULL"
            " AND btrim(ticket_reason) <> '' AND severity = 'BLOCKING')",
            name="other_needs_origin",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    action_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("action_items.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id")
    )  # DOC_MISSING처럼 문서가 없는 오류는 NULL
    error_code: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_set_version: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ErrorTicketStatus.OPEN.value
    )
    assigned_department: Mapped[str | None] = mapped_column(String(32))
    created_stage: Mapped[str | None] = mapped_column(String(16))  # OTHER만: ASSIGNEE/REVIEWER
    created_by: Mapped[str | None] = mapped_column(String(64))  # OTHER만: 만든 사람 actor_id
    ticket_reason: Mapped[str | None] = mapped_column(Text)  # OTHER만: 티켓을 만든 사유(반려·지적) 원문
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __mapper_args__ = {"version_id_col": row_version}


class ReleaseApproval(Base):
    """contracts §3.2·§8: document(DocRef), status(ACTIVE/REVOKED).

    공개 승인은 DocRef(ID·버전·해시) 단위입니다. 물리 삭제는 DB 트리거로 막습니다 (contracts §8-4).
    """

    __tablename__ = "release_approvals"
    __table_args__ = (enum_check("status", ReleaseApprovalStatus),)

    id: Mapped[uuid.UUID] = uuid_pk()
    audit_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_sessions.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False, index=True
    )
    document_version: Mapped[str] = mapped_column(String(32), nullable=False)
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ReleaseApprovalStatus.ACTIVE.value
    )
    comment: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_at: Mapped[datetime] = created_at()
    revoked_by: Mapped[str | None] = mapped_column(String(64))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(Text)
