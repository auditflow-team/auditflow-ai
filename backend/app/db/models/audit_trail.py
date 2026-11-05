"""Audit Trail (contracts §6). append-only: UPDATE·DELETE는 DB 트리거가 막습니다."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Identity, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at


class AuditEvent(Base):
    """contracts §6.2 공통 필드. event_type 값 목록은 §6.1 (이름 PROPOSED)."""

    __tablename__ = "audit_events"

    # 기록 순서를 보장하려고 UUID 대신 증가하는 정수를 씀
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_department_code: Mapped[str | None] = mapped_column(String(32))
    audit_session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = created_at()
