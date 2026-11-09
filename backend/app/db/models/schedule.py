"""일정 칸 (contracts §3.4 Ready & Schedule, #90 합의). API·화면은 유수환, 테이블은 신예림.

DB가 지키는 규칙
- 같은 감사관의 CONFIRMED 칸끼리 시간이 겹치면 안 됨: PostgreSQL 배제 제약
  ex_schedule_slots_auditor_no_overlap (마이그레이션에서 생성, btree_gist). API는 미리 검사해 409 SCHEDULE_CONFLICT,
  DB 제약에 걸려도 같은 409로 바꿉니다 (유수환).
- Action Item 하나에 CONFIRMED 칸은 한 번에 1개 (부분 UNIQUE 인덱스).
- 확정 후에는 고치지 않고 취소(사유 필수) 후 새로 배치합니다 → CANCELLED면 cancel_reason 필수.
- ACTION_ITEM 칸만 action_item_id가 있고, FIXED·BREAK는 없음.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_check
from app.db.enums import ScheduleSlotKind, ScheduleSlotStatus
from app.db.models._common import created_at, updated_at, uuid_pk


class ScheduleSlot(Base):
    __tablename__ = "schedule_slots"
    __table_args__ = (
        enum_check("kind", ScheduleSlotKind),
        enum_check("status", ScheduleSlotStatus),
        CheckConstraint("ends_at > starts_at", name="ends_after_starts"),
        CheckConstraint("(kind = 'ACTION_ITEM') = (action_item_id IS NOT NULL)", name="action_item_only_for_review"),
        CheckConstraint(
            "status <> 'CANCELLED' OR (cancel_reason IS NOT NULL AND btrim(cancel_reason) <> '')",
            name="cancel_needs_reason",
        ),
        Index(
            "uq_schedule_slots_one_confirmed_per_item", "action_item_id", unique=True,
            postgresql_where=text("status = 'CONFIRMED'"),
        ),  # fmt: skip
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    audit_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_sessions.id"), nullable=False, index=True
    )
    auditor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("auditors.auditor_id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    action_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("action_items.id"))
    label: Mapped[str | None] = mapped_column(String(200))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ScheduleSlotStatus.CONFIRMED.value)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()
