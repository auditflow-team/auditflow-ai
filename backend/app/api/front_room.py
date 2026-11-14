"""Front Room 결과 기록·조회 API (담당: 유수환, 테이블: 신예림). contracts §5-H (2026-11-06 합의, P8).

- 값: AUDITED(감사 완료) · PASS · FAIL (+ 예전 값 IN_FRONT_ROOM 대응 중). **Action Item 상태가 아닙니다** — AUDIT_READY는 그대로 둡니다.
- Fail 구분 fail_severity: MAJOR · MINOR (FAIL일 때만, 없으면 검토 중). 다른 결과에 주면 422 (2026-11-14 팀 확인).
- 이력으로 쌓습니다 (덮어쓰지 않음, DB 트리거가 UPDATE·DELETE 거부). 현재 결과 = 그 건의 가장 최근 행.
- AUDIT_READY일 때만 기록, 아니면 409 INVALID_STATE_TRANSITION (reason NOT_AUDIT_READY). 감사 종료 뒤에는 409 (§3.5).
- 누가 (2026-11-10 유수환 결정, 담당자 자율): 감독관 앞에서 기록하는 SCRIBE, 또는 그 건을 제시하는 담당자 본인(ASSIGNEE).
- 기록: FRONT_ROOM_RESULT_RECORDED (결과, Fail 구분, 기록자, 메모).

POST /action-items/{id}/front-room-results   {result, fail_severity?, memo?} → 201
GET  /front-room-results?audit_session_id=    → {items: [...]} 최근 순 (이력 전체, 화면이 건별 최근 값을 씀)
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import NOT_FOUND, ApiError
from app.db.enums import ActionItemStatus as AIS
from app.db.enums import Role
from app.db.models import ActionItem, AuditSession, FrontRoomResultRecord
from app.governance.actor_check import ActorRejected
from app.governance.audit_trail import ActorContext, EventType, record_event, to_json_value
from app.governance.session_guard import ensure_session_open

router = APIRouter(route_class=TransactionalRoute, tags=["front room result (유수환)"])

RECORDERS = {Role.SCRIBE.value, Role.ASSIGNEE.value}
MEMO_MAX = 1000


class ResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: Literal["IN_FRONT_ROOM", "AUDITED", "PASS", "FAIL"]
    fail_severity: Literal["MAJOR", "MINOR"] | None = None
    memo: str | None = Field(default=None, max_length=MEMO_MAX)

    @model_validator(mode="after")
    def _severity_only_for_fail(self) -> "ResultIn":
        if self.fail_severity is not None and self.result != "FAIL":
            raise ValueError("fail_severity는 result가 FAIL일 때만 줄 수 있습니다")
        return self


def result_out(r: FrontRoomResultRecord) -> dict:
    return to_json_value({
        "id": r.id, "audit_session_id": r.audit_session_id, "action_item_id": r.action_item_id, "result": r.result,
        "fail_severity": r.fail_severity, "memo": r.memo, "recorded_by": r.recorded_by, "recorded_at": r.recorded_at,
    })  # fmt: skip


@router.post("/action-items/{action_item_id}/front-room-results", status_code=201)
def record_front_room_result(
    action_item_id: uuid.UUID, body: ResultIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
) -> dict:
    """결과 1건을 이력에 추가합니다. 역할(403) → 건(404) → 세션 종료(409) → 본인 담당(403) → AUDIT_READY(409) 순서."""
    if actor.role not in RECORDERS:
        raise ActorRejected("ROLE_NOT_ALLOWED", f"Front Room 결과는 SCRIBE 또는 그 건의 담당자만 기록합니다 (요청 역할: {actor.role})")
    item = db.get(ActionItem, action_item_id, with_for_update=True)
    if item is None:
        raise ApiError(404, NOT_FOUND, f"Action Item {action_item_id}이(가) 없습니다")
    ensure_session_open(db, item.audit_session_id)
    if actor.role == Role.ASSIGNEE.value and actor.actor_id != item.assignee_id:
        raise ActorRejected("NOT_ITEM_ASSIGNEE", "이 Action Item의 담당자만 결과를 기록할 수 있습니다")
    if item.status != AIS.AUDIT_READY.value:
        raise ApiError(409, "INVALID_STATE_TRANSITION", f"감사 대기(AUDIT_READY)인 Action Item만 결과를 기록할 수 있습니다 (지금: {item.status})",
                       {"reason": "NOT_AUDIT_READY", "status": item.status})  # fmt: skip
    memo = (body.memo or "").strip() or None
    row = FrontRoomResultRecord(audit_session_id=item.audit_session_id, action_item_id=item.id, result=body.result,
                                fail_severity=body.fail_severity, memo=memo, recorded_by=actor.actor_id)  # fmt: skip
    db.add(row)
    db.flush()
    db.refresh(row)  # recorded_at (DB 기본값)
    record_event(
        db, event_type=EventType.FRONT_ROOM_RESULT_RECORDED, actor=actor, entity_type="action_item", entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={"front_room_result_id": row.id, "result": row.result, "fail_severity": row.fail_severity, "recorded_by": actor.actor_id, "memo": memo,
                 "display_no": item.display_no},
    )  # fmt: skip
    return result_out(row)


@router.get("/front-room-results")
def list_front_room_results(
    audit_session_id: uuid.UUID, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
) -> dict:
    """세션의 결과 이력 전체 (최근 순). 현재 결과는 건별 첫 행입니다."""
    if db.get(AuditSession, audit_session_id) is None:
        raise ApiError(404, NOT_FOUND, f"감사 세션 {audit_session_id}이(가) 없습니다")
    rows = db.scalars(
        select(FrontRoomResultRecord).where(FrontRoomResultRecord.audit_session_id == audit_session_id)
        .order_by(FrontRoomResultRecord.recorded_at.desc(), FrontRoomResultRecord.id.desc())
    )  # fmt: skip
    return {"items": [result_out(r) for r in rows]}
