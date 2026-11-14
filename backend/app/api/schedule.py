"""일정 API (담당: 유수환). contracts §3.4 Ready & Schedule, 경로 `/api/v1/schedule-slots...` (PROPOSED).

```
AUDIT_READY Action Item ──(일정 담당자 배치)──▶ 일정 칸 CONFIRMED ──▶ SCHEDULE_CONFIRMED ──▶ 알림 T-30·T-10 (최윤지)
                                                    └─ 바꾸려면: 취소(사유) ──▶ SCHEDULE_CANCELLED ──▶ 새로 배치
```

- 배치·취소는 `SCHEDULER` 역할만 (아니면 403 ACCESS_DENIED, reason ROLE_NOT_ALLOWED). 조회는 누구나(공통 요청 주체 확인만).
- 배치 = 바로 확정(CONFIRMED). 확정 후에는 고치지 않고 취소(사유 필수) 후 새로 배치합니다.
- API로는 Action Item 리뷰 칸(`ACTION_ITEM`)만 만듭니다. 감사관 고정 일정(`FIXED`)·휴식(`BREAK`)은 MVP에서 시드로 넣습니다.
- 겹침: 같은 감사관의 CONFIRMED 칸과 시간이 겹치면 409 SCHEDULE_CONFLICT. 미리 검사하고, 동시에 배치해 DB 배제 제약
  (ex_schedule_slots_auditor_no_overlap)에 걸려도 같은 409로 바꿉니다. 시간 범위는 DB와 같이 [시작, 끝) — 끝과 다음 시작이
  같으면 겹치지 않습니다.
- Action Item 하나에 CONFIRMED 칸은 한 번에 1개 (uq_schedule_slots_one_confirmed_per_item) → 409 INVALID_STATE_TRANSITION
  (reason ALREADY_SCHEDULED).
- 시간은 시간대가 있는 ISO 8601만 받고 UTC로 돌려줍니다 (contracts §2).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import NOT_FOUND, VALIDATION_ERROR, ApiError
from app.db.enums import ActionItemStatus as AIS
from app.db.enums import Role, ScheduleSlotKind, ScheduleSlotStatus
from app.db.models import ActionItem, AuditSession, Auditor, ScheduleSlot
from app.governance.actor_check import require_role
from app.governance import qa_check
from app.governance.audit_trail import ActorContext, EventType, record_event, to_json_value
from app.governance.session_guard import ensure_session_open

router = APIRouter(route_class=TransactionalRoute, tags=["schedule (유수환)"])

SCHEDULE_CONFLICT = "SCHEDULE_CONFLICT"  # contracts §4.5
_OVERLAP = "ex_schedule_slots_auditor_no_overlap"
_ONE_PER_ITEM = "uq_schedule_slots_one_confirmed_per_item"
CONFIRMED = ScheduleSlotStatus.CONFIRMED.value


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SlotCreateIn(_In):
    """Action Item 리뷰 칸 배치 = 확정."""

    action_item_id: uuid.UUID
    auditor_id: uuid.UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    label: str | None = Field(default=None, max_length=200)  # 없으면 "A-01 제목"


class SlotCancelIn(_In):
    cancel_reason: str = Field(min_length=1, max_length=1000)


def slot_out(s: ScheduleSlot) -> dict:
    return to_json_value({
        "id": s.id, "audit_session_id": s.audit_session_id, "auditor_id": s.auditor_id, "kind": s.kind,
        "action_item_id": s.action_item_id, "label": s.label,
        "starts_at": s.starts_at.astimezone(timezone.utc), "ends_at": s.ends_at.astimezone(timezone.utc),
        "status": s.status, "cancel_reason": s.cancel_reason,
    })  # fmt: skip


def _overlapping(db: Session, auditor_id: uuid.UUID, starts_at: datetime, ends_at: datetime) -> ScheduleSlot | None:
    """같은 감사관의 CONFIRMED 칸 중 [starts_at, ends_at)와 겹치는 것 (DB 배제 제약과 같은 기준)."""
    return db.scalar(
        select(ScheduleSlot)
        .where(
            ScheduleSlot.auditor_id == auditor_id, ScheduleSlot.status == CONFIRMED,
            ScheduleSlot.starts_at < ends_at, ScheduleSlot.ends_at > starts_at,
        )
        .order_by(ScheduleSlot.starts_at)
        .limit(1)
    )  # fmt: skip


def _conflict(other: ScheduleSlot | None) -> ApiError:
    details = {"conflicting_slot": slot_out(other)} if other is not None else {}
    return ApiError(409, SCHEDULE_CONFLICT, "같은 감사관의 확정 일정과 시간이 겹칩니다", details)


@router.get("/schedule-slots")
def list_schedule_slots(
    audit_session_id: uuid.UUID,
    status: ScheduleSlotStatus | None = None,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
):
    """세션의 일정 칸 (시작 시각 → 감사관 순). 고정 일정·휴식도 함께 돌려줘 화면이 감사관 열에 그립니다."""
    if db.get(AuditSession, audit_session_id) is None:
        raise ApiError(404, NOT_FOUND, f"감사 세션 {audit_session_id}이(가) 없습니다")
    cond = [ScheduleSlot.audit_session_id == audit_session_id]
    if status is not None:
        cond.append(ScheduleSlot.status == status.value)
    rows = db.scalars(select(ScheduleSlot).where(*cond).order_by(ScheduleSlot.starts_at, ScheduleSlot.auditor_id, ScheduleSlot.id))
    return {"items": [slot_out(s) for s in rows]}


@router.post("/schedule-slots", status_code=201)
def create_schedule_slot(body: SlotCreateIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)):
    """감사 대기(AUDIT_READY) Action Item을 감사관 일정에 배치하고 바로 확정합니다 (SCHEDULE_CONFIRMED)."""
    require_role(actor, Role.SCHEDULER)
    if body.ends_at <= body.starts_at:
        raise ApiError(422, VALIDATION_ERROR, "끝 시각은 시작 시각보다 뒤여야 합니다", {"reason": "ENDS_BEFORE_STARTS"})
    item = db.get(ActionItem, body.action_item_id, with_for_update=True)  # 같은 건을 동시에 배치하지 않게 잠금
    if item is None:
        raise ApiError(404, NOT_FOUND, f"Action Item {body.action_item_id}이(가) 없습니다")
    ensure_session_open(db, item.audit_session_id)
    auditor = db.get(Auditor, body.auditor_id)
    if auditor is None or auditor.audit_session_id != item.audit_session_id:
        raise ApiError(422, VALIDATION_ERROR, "이 감사 세션의 감사관이 아닙니다", {"reason": "UNKNOWN_AUDITOR"})
    if item.status != AIS.AUDIT_READY.value:
        raise ApiError(409, "INVALID_STATE_TRANSITION", f"감사 대기(AUDIT_READY)인 Action Item만 배치할 수 있습니다 (지금: {item.status})",
                       {"reason": "NOT_AUDIT_READY", "status": item.status})  # fmt: skip
    if not qa_check.is_qa_approved(db, item):  # 2026-11-13: QA 승인 뒤에만 일정 수립
        raise ApiError(409, "INVALID_STATE_TRANSITION", "QA 승인 전이라 일정을 배치할 수 없습니다", {"reason": "QA_NOT_APPROVED"})
    already = db.scalar(select(ScheduleSlot.id).where(ScheduleSlot.action_item_id == item.id, ScheduleSlot.status == CONFIRMED))
    if already is not None:
        raise ApiError(409, "INVALID_STATE_TRANSITION", "이미 확정된 일정이 있습니다. 바꾸려면 먼저 취소하세요",
                       {"reason": "ALREADY_SCHEDULED", "schedule_slot_id": str(already)})  # fmt: skip
    if other := _overlapping(db, auditor.auditor_id, body.starts_at, body.ends_at):
        raise _conflict(other)

    slot = ScheduleSlot(
        audit_session_id=item.audit_session_id, auditor_id=auditor.auditor_id, kind=ScheduleSlotKind.ACTION_ITEM.value,
        action_item_id=item.id, label=(body.label or f"{item.display_no or ''} {item.title}").strip()[:200],
        starts_at=body.starts_at, ends_at=body.ends_at, status=CONFIRMED,
    )  # fmt: skip
    try:
        with db.begin_nested():  # 미리 검사와 저장 사이에 다른 사람이 먼저 배치한 경우 → DB 제약
            db.add(slot)
            db.flush()
    except IntegrityError as exc:
        msg = str(exc.orig)
        if _OVERLAP in msg:
            raise _conflict(_overlapping(db, auditor.auditor_id, body.starts_at, body.ends_at)) from exc
        if _ONE_PER_ITEM in msg:
            raise ApiError(409, "INVALID_STATE_TRANSITION", "이미 확정된 일정이 있습니다. 바꾸려면 먼저 취소하세요",
                           {"reason": "ALREADY_SCHEDULED"}) from exc  # fmt: skip
        raise
    record_event(
        db, event_type=EventType.SCHEDULE_CONFIRMED, actor=actor, entity_type="schedule_slot", entity_id=slot.id,
        audit_session_id=slot.audit_session_id,
        payload={"schedule_slot_id": slot.id, "action_item_id": item.id, "display_no": item.display_no,
                 "auditor_id": auditor.auditor_id, "starts_at": slot.starts_at.astimezone(timezone.utc),
                 "ends_at": slot.ends_at.astimezone(timezone.utc), "assignee_id": item.assignee_id,
                 "reviewer_id": item.reviewer_id},
    )  # fmt: skip
    return slot_out(slot)


@router.post("/schedule-slots/{slot_id}/cancel")
def cancel_schedule_slot(
    slot_id: uuid.UUID, body: SlotCancelIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
):
    """확정 일정 취소 (사유 필수, SCHEDULE_CANCELLED). 취소한 칸은 남겨 두고, 바꾸려면 새로 배치합니다."""
    require_role(actor, Role.SCHEDULER)
    reason = body.cancel_reason.strip()
    if not reason:
        raise ApiError(422, VALIDATION_ERROR, "취소 사유가 필요합니다", {"reason": "CANCEL_REASON_REQUIRED"})
    slot = db.get(ScheduleSlot, slot_id, with_for_update=True)
    if slot is None:
        raise ApiError(404, NOT_FOUND, f"일정 {slot_id}이(가) 없습니다")
    ensure_session_open(db, slot.audit_session_id)
    if slot.status != CONFIRMED:
        raise ApiError(409, "INVALID_STATE_TRANSITION", "이미 취소된 일정입니다", {"reason": "ALREADY_CANCELLED"})
    slot.status = ScheduleSlotStatus.CANCELLED.value
    slot.cancel_reason = reason
    db.flush()
    record_event(
        db, event_type=EventType.SCHEDULE_CANCELLED, actor=actor, entity_type="schedule_slot", entity_id=slot.id,
        audit_session_id=slot.audit_session_id,
        payload={"schedule_slot_id": slot.id, "action_item_id": slot.action_item_id, "cancel_reason": reason},
    )  # fmt: skip
    return slot_out(slot)
