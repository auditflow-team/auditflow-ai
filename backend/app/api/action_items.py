"""Action Item API (담당: 유수환). contracts §3 "Action Item 조회·수정·확인", §3.1 공통 표현.

경로는 contracts §3의 PROPOSED 경로(`/api/v1/action-items/...`)이고, 요청·응답 필드가 계약입니다.
- 요청 주체는 get_actor(MOCK, 헤더). 공통 확인 함수(미등록·비활성·역할 불일치 → 403)는 신예림님이 모든 API에 연결합니다.
- 입력 모델은 모르는 필드를 거부합니다(extra="forbid").
- 상태 전이는 상태 머신(신예림), 부서·담당자 배정은 app.action_items.assignment(유수환)를 호출만 합니다.
- commit은 TransactionalRoute가 응답 직전에 합니다. 오류가 나면 아무것도 저장되지 않습니다.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.action_items.gate import check_confirmable
from app.action_items.assignment import (
    REASON_MAX_LENGTH,
    AssignmentError,
    confirm_and_assign,
    needs_reassignment_map,
    reassign_action_item,
)
from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import NOT_FOUND, VALIDATION_ERROR, ApiError
from app.db.display_no import next_display_no
from app.db.enums import ActionItemStatus as AIS
from app.db.enums import Role, ScheduleSlotStatus
from app.governance.actor_check import ActorRejected
from app.governance.session_guard import ensure_session_open
from app.db.models import ActionItem, AuditRequest, DepartmentAssignment, ScheduleSlot
from app.governance import qa_check
from app.governance.audit_trail import ActorContext, EventType, record_event, to_json_value
from app.governance.state_machine import SCOPE_FIELDS
from app.master_data import EVIDENCE_TYPES

router = APIRouter(route_class=TransactionalRoute, tags=["action-items (유수환)"])

MAX_LIMIT = 200
REQUEST_TEXT_MAX_LENGTH = 2000
_EDITABLE = ("title", "description", "evidence_type_codes", *SCOPE_FIELDS, "request_text")
# 이 칸이 바뀌었는데 같은 요청에 request_text가 없으면, 저장된 request_text는 낡은 것으로 보고 비웁니다 (PROPOSED, contracts §3.1).
# 비우면 자동 검색이 막히고(REQUEST_TEXT_MISSING), 직원이 request_text를 다시 적어야 합니다. 증빙 유형만 바꾼 경우는 그대로 둡니다.
_REQUEST_TEXT_DEPENDS_ON = ("title", "description", *SCOPE_FIELDS)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActionItemPatchIn(_In):
    """DRAFT 수정. 보낸 칸만 바꿉니다. 범위 칸의 null = DRAFT에서는 '미확인' (contracts §3.1)."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    evidence_type_codes: list[str] | None = None
    product_code: str | None = Field(default=None, max_length=32)
    lot_code: str | None = Field(default=None, max_length=32)
    change_number: str | None = Field(default=None, max_length=32)
    # 자동 검색 입력 문장 (PROPOSED). null 또는 공백이면 비움
    request_text: str | None = Field(default=None, max_length=REQUEST_TEXT_MAX_LENGTH)
    expected_row_version: int | None = None


class ConfirmIn(_In):
    """확정: 빈 범위 칸은 '제한 없음'을 명시해야 함 — 서버(상태 머신)가 다시 확인 (contracts §3.1)."""

    unrestricted_scope_fields: list[Literal["product_code", "lot_code", "change_number"]] = []
    expected_row_version: int | None = None


class ReassignIn(_In):
    """담당자 변경 (contracts §3.1 P5) · 비활성 인원 재배정 (proposal-people-registry.md §4). 책임자는 서버가 정합니다."""

    new_assignee_id: str | None = Field(default=None, max_length=64)  # 책임자만 다시 지정할 때(BACK_ROOM_LEAD)는 비움
    reason: str = Field(min_length=1, max_length=REASON_MAX_LENGTH)
    expected_row_version: int | None = None


class ManualCreateIn(_In):
    audit_request_id: uuid.UUID
    source: Literal["MANUAL"] = "MANUAL"
    title: str = Field(default="새 Action Item", min_length=1, max_length=255)
    description: str = ""
    evidence_type_codes: list[str] = []


# 업무 행동을 할 수 없는 역할 (contracts §1: ADMIN은 인원 관리만, 문서 열람·검색·업무 행동 권한 없음)
NO_BUSINESS_ACTION_ROLES = frozenset({Role.ADMIN.value})


def ensure_business_actor(actor: ActorContext) -> None:
    """감사 요청 등록·Action Item 수정·확정·직접 추가·담당자 변경 전에 부릅니다. ADMIN이면 403 ROLE_NOT_ALLOWED.

    건 존재 여부(404)보다 먼저 확인합니다 (다른 역할 검사와 같은 순서).
    """
    if actor.role in NO_BUSINESS_ACTION_ROLES:
        raise ActorRejected("ROLE_NOT_ALLOWED", f"{actor.role} 역할은 업무 행동을 할 수 없습니다 (인원 관리 전용, contracts §1)")


def _check_codes(codes: list[str]) -> None:
    """모르는 증빙 코드 422. 부서가 섞여도 됨 (2026-11-13, contracts §3.1 — 담당은 첫 번째 증빙 코드 기준)."""
    if unknown := [c for c in codes if c not in EVIDENCE_TYPES]:
        raise ApiError(422, VALIDATION_ERROR, f"마스터 데이터에 없는 증빙 코드입니다: {unknown}", {"reason": "UNKNOWN_EVIDENCE_CODE"})


_DISPLAY_NO_UNIQUE = "uq_action_items_session_display_no"
_DISPLAY_NO_TRIES = 3


def add_with_display_no(db: Session, item: ActionItem, auditor_id: uuid.UUID) -> None:
    """Action Item을 저장하면서 감사관별 화면 번호(A-01)를 붙입니다 (contracts §3.1).

    요청의 감사관 ID는 NOT NULL입니다. 번호는 next_display_no(신예림)가 감사관 행을 잠그고 매기며,
    UNIQUE 제약에 걸리면 다음 번호로 다시 시도합니다.
    """
    for _ in range(_DISPLAY_NO_TRIES):
        item.display_no = next_display_no(db, auditor_id)  # 감사관 행의 순번은 savepoint 밖에서 올라감
        try:
            with db.begin_nested():
                db.add(item)
                db.flush()
            return
        except IntegrityError as exc:
            if _DISPLAY_NO_UNIQUE not in str(exc.orig):
                raise
    raise ApiError(409, "INVALID_STATE_TRANSITION", "화면 번호를 매기지 못했습니다. 다시 시도하세요", {"reason": "DISPLAY_NO_CONFLICT"})


def items_out(db: Session, items: list[ActionItem]) -> list[dict]:
    """contracts §3.1 응답 모양 (감사 요청 등록 API도 같이 씀).

    status_changed_at은 상태 머신이 DB 시각(func.now())으로 넣으므로, 먼저 flush해 저장된 값을 읽습니다.
    """
    db.flush()
    ids = [i.id for i in items]
    depts: dict[uuid.UUID, list[str]] = {i: [] for i in ids}
    if ids:
        for row in db.scalars(select(DepartmentAssignment).where(DepartmentAssignment.action_item_id.in_(ids))):
            depts[row.action_item_id].append(row.department_code)
    needs = needs_reassignment_map(db, items)
    # 화면 단계 이름용 (2026-11-13 ADR-017): QA 승인됨 = 일정 수립 중, 확정 일정 있음 = 감사 대기 중
    qa_ok = {i.id for i in items if qa_check.is_qa_approved(db, i)}
    scheduled = set(db.scalars(select(ScheduleSlot.action_item_id).where(
        ScheduleSlot.action_item_id.in_(ids), ScheduleSlot.status == ScheduleSlotStatus.CONFIRMED.value))) if ids else set()  # fmt: skip
    return [
        to_json_value({
            "id": i.id, "audit_session_id": i.audit_session_id, "audit_request_id": i.audit_request_id, "display_no": i.display_no,
            "title": i.title, "description": i.description, "evidence_type_codes": list(i.evidence_type_codes),
            "status": i.status, "status_changed_at": i.status_changed_at, "department_codes": sorted(depts[i.id]),
            "assignee_id": i.assignee_id, "reviewer_id": i.reviewer_id, "needs_reassignment": needs[i.id],
            "source": i.source, "product_code": i.product_code, "lot_code": i.lot_code, "change_number": i.change_number,
            "request_text": i.request_text, "row_version": i.row_version,
            "qa_approved": i.id in qa_ok, "scheduled": i.id in scheduled,
        })
        for i in items
    ]  # fmt: skip


def _get(db: Session, action_item_id: uuid.UUID, *, lock: bool = False) -> ActionItem:
    item = db.get(ActionItem, action_item_id, with_for_update=lock)
    if item is None:
        raise ApiError(404, NOT_FOUND, f"Action Item {action_item_id}이(가) 없습니다")
    return item


@router.get("/action-items")
def list_action_items(
    audit_session_id: uuid.UUID,
    status: AIS | None = None,
    limit: int = Query(default=50, ge=1, le=MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
):
    """contracts §2 목록 응답. needs_reassignment는 조회할 때 계산합니다(저장하지 않음)."""
    cond = [ActionItem.audit_session_id == audit_session_id]
    if status is not None:
        cond.append(ActionItem.status == status.value)
    total = db.scalar(select(func.count()).select_from(ActionItem).where(*cond))
    items = list(db.scalars(select(ActionItem).where(*cond).order_by(ActionItem.created_at, ActionItem.id).limit(limit).offset(offset)))
    return {"items": items_out(db, items), "total": total, "limit": limit, "offset": offset}


@router.get("/action-items/{action_item_id}")
def get_action_item(action_item_id: uuid.UUID, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)):
    return items_out(db, [_get(db, action_item_id)])[0]


@router.patch("/action-items/{action_item_id}")
def update_action_item(
    action_item_id: uuid.UUID, body: ActionItemPatchIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
):
    """DRAFT만 수정합니다. 바뀐 칸의 전·후 값을 ACTION_ITEM_EDITED로 남깁니다."""
    ensure_business_actor(actor)
    item = _get(db, action_item_id, lock=True)
    ensure_session_open(db, item.audit_session_id)  # 종료 뒤 변경 금지 (contracts §3.5) → 409 AUDIT_SESSION_CLOSED
    if item.status != AIS.DRAFT.value:
        raise ApiError(409, "INVALID_STATE_TRANSITION", f"{item.status} 상태의 Action Item은 수정할 수 없습니다 (DRAFT만)")
    if body.expected_row_version is not None and body.expected_row_version != item.row_version:
        raise ApiError(409, "ROW_VERSION_CONFLICT", "다른 사람이 먼저 수정했습니다. 새로 불러온 뒤 다시 시도하세요")
    sent = body.model_dump(exclude_unset=True, exclude={"expected_row_version"})
    if "title" in sent and sent["title"] is None:
        raise ApiError(422, VALIDATION_ERROR, "제목은 비울 수 없습니다")
    if "evidence_type_codes" in sent:
        sent["evidence_type_codes"] = list(dict.fromkeys(sent["evidence_type_codes"] or []))  # 순서 유지, 중복 제거
        _check_codes(sent["evidence_type_codes"])
    if "description" in sent and sent["description"] is None:
        sent["description"] = ""
    if "request_text" in sent:
        sent["request_text"] = (sent["request_text"] or "").strip() or None
    before = {f: getattr(item, f) for f in sent if f in _EDITABLE}
    changed = {f: v for f, v in sent.items() if f in _EDITABLE and before[f] != v}
    # 일관성 (PROPOSED): 요청 내용·범위를 바꾸면서 request_text를 같이 보내지 않으면 낡은 request_text를 비움
    cleared = None
    if (set(changed) & set(_REQUEST_TEXT_DEPENDS_ON)) and "request_text" not in sent and item.request_text is not None:
        before["request_text"] = item.request_text
        changed["request_text"] = None
        cleared = sorted(set(changed) & set(_REQUEST_TEXT_DEPENDS_ON))
    if changed:
        for f, v in changed.items():
            setattr(item, f, v)
        db.flush()
        payload = {"before": {f: before[f] for f in changed}, "after": changed}
        if cleared:
            payload["request_text_cleared_because"] = cleared
        record_event(
            db, event_type=EventType.ACTION_ITEM_EDITED, actor=actor, entity_type="action_item", entity_id=item.id,
            audit_session_id=item.audit_session_id, payload=payload,
        )  # fmt: skip
    return items_out(db, [item])[0]


@router.post("/action-items/{action_item_id}/confirm")
def confirm_action_item(
    action_item_id: uuid.UUID, body: ConfirmIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
):
    """확인 화면의 '확정': DRAFT → CONFIRMED(ACTION_ITEM_CONFIRMED) → 부서·담당자·책임자 배정 → ASSIGNED(DEPARTMENT_ASSIGNED).

    한 트랜잭션입니다. 배정을 못 하면(기본 담당자 비활성 등) 확정도 저장되지 않습니다.
    """
    ensure_business_actor(actor)
    item = _get(db, action_item_id)
    _check_codes(list(item.evidence_type_codes))  # 부서 섞임은 확정 전에 422로 (DRAFT에서 나누기)
    # 검증 게이트 (PROPOSED, contracts §3.1): 빈 증빙 유형·잘못된 범위 칸·request_text와 범위 불일치는 배정 전에 422.
    # 배정 함수(confirm_and_assign)는 그대로이며, 게이트를 통과한 경우에만 호출합니다.
    if item.status == AIS.DRAFT.value:
        gate = check_confirmable(item)
        if not gate.ok:
            raise ApiError(422, VALIDATION_ERROR, "확정 전 검증을 통과하지 못했습니다: " + "; ".join(f.message for f in gate.blocking),
                           {"reason": "ACTION_ITEM_GATE", "findings": gate.by_severity("BLOCKING"),
                            "warnings": gate.by_severity("WARNING")})  # fmt: skip
    try:
        item = confirm_and_assign(
            db, action_item_id, actor=actor,
            unrestricted_scope_fields=body.unrestricted_scope_fields, expected_row_version=body.expected_row_version,
        )  # fmt: skip
    except AssignmentError as exc:
        raise ApiError(exc.http_status, exc.error_code, str(exc), {"reason": exc.reason} if exc.reason else {}) from exc
    return items_out(db, [item])[0]


@router.post("/action-items/{action_item_id}/reassign")
def reassign(action_item_id: uuid.UUID, body: ReassignIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)):
    """담당자 변경. 담당자 본인(ASSIGNEE) 또는 담당자·책임자가 비활성일 때 BACK_ROOM_LEAD만 (403 ACCESS_DENIED).

    ASSIGNED·COLLECTING에서만 (아니면 409). 상태는 바꾸지 않고 ASSIGNEE_CHANGED(이전·새 담당자·책임자, 사유)를 남깁니다.
    """
    ensure_business_actor(actor)
    ensure_session_open(db, _get(db, action_item_id).audit_session_id)  # 종료 뒤 변경 금지 (contracts §3.5)
    try:
        item = reassign_action_item(
            db, action_item_id, actor=actor, new_assignee_id=body.new_assignee_id, reason=body.reason,
            expected_row_version=body.expected_row_version,
        )  # fmt: skip
    except AssignmentError as exc:
        raise ApiError(exc.http_status, exc.error_code, str(exc), {"reason": exc.reason} if exc.reason else {}) from exc
    return items_out(db, [item])[0]


@router.post("/action-items", status_code=201)
def create_manual_action_item(body: ManualCreateIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)):
    """확인 화면에서 직접 추가 (source = MANUAL, DRAFT). 감사 요청에 속해야 하고, 그 요청 감사관의 다음 번호를 받습니다."""
    ensure_business_actor(actor)
    req = db.get(AuditRequest, body.audit_request_id)
    if req is None:
        raise ApiError(404, NOT_FOUND, f"감사 요청 {body.audit_request_id}이(가) 없습니다")
    ensure_session_open(db, req.audit_session_id)  # 종료 뒤 변경 금지 (contracts §3.5)
    codes = list(dict.fromkeys(body.evidence_type_codes))
    if codes:
        _check_codes(codes)
    item = ActionItem(
        audit_session_id=req.audit_session_id, audit_request_id=req.id, title=body.title, description=body.description,
        evidence_type_codes=codes, status=AIS.DRAFT.value, source="MANUAL",
    )  # fmt: skip
    add_with_display_no(db, item, req.auditor_id)  # 같은 요청의 감사관 번호를 이어서 받음
    record_event(
        db, event_type=EventType.ACTION_ITEM_EDITED, actor=actor, entity_type="action_item", entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={"change": "CREATED_MANUALLY", "after": {"title": item.title, "evidence_type_codes": codes, "source": "MANUAL"}},
    )  # fmt: skip
    return items_out(db, [item])[0]
