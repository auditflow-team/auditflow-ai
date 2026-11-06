"""Front Room 결과 이력 (contracts §5-H, 2026-11-06 합의 P8). 기록 API는 유수환, 테이블은 신예림.

- 결과는 Action Item 상태가 아닙니다. AUDIT_READY는 그대로 두고, 이 테이블에 **이력으로 쌓습니다** (덮어쓰지 않음).
  현재 결과 = 그 Action Item의 가장 최근 행.
- UPDATE·DELETE·TRUNCATE는 DB 트리거가 거부합니다 (audit_events와 같은 방식). 잘못 기록했으면 새 행으로 바로잡습니다.
- 'AUDIT_READY 이후에만 기록, 아니면 409'는 기록 API(유수환)가 검사합니다. DB는 상태를 보지 않습니다.
"""

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_check
from app.db.enums import FrontRoomResult
from app.db.models._common import created_at, uuid_pk


class FrontRoomResultRecord(Base):
    __tablename__ = "front_room_results"
    __table_args__ = (enum_check("result", FrontRoomResult),)

    id: Mapped[uuid.UUID] = uuid_pk()
    audit_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_sessions.id"), nullable=False, index=True
    )
    action_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("action_items.id"), nullable=False, index=True
    )
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    memo: Mapped[str | None] = mapped_column(Text)
    # 기록자 actor_id. 다른 기록 칸(selected_by 등)과 같이 people FK는 두지 않음 (actor 전달 방식 TBD, 헤더 MOCK)
    recorded_by: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[datetime] = created_at()
