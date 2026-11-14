"""감사 요청 등록 API (담당: 유수환). contracts §3 `POST /api/v1/audit-requests`, ADR-007 2~3단계.

요청 원문 저장(AUDIT_REQUEST_CREATED) → LLM 추출(app.action_items.extraction) → DRAFT Action Item 저장
(ACTION_ITEMS_EXTRACTED, 모델·프롬프트 버전 포함). 결과는 모두 DRAFT 후보이고, 사용자가 확인해야 다음 단계로 갑니다.

- LLM은 요청문을 Action Item 후보로 나누는 일만 합니다. 판정·승인은 하지 않습니다 (contracts §0-3, ADR-004).
- **추출이 실패해도 요청 원문은 저장합니다.** Scribe가 다시 입력하지 않고 Action Item을 직접 추가할 수 있게 하기 위함입니다.
  응답의 extraction.status = "FAILED"로 알리고, 실패도 ACTION_ITEMS_EXTRACTED(status=FAILED)로 남깁니다 (PROPOSED).
- LLM은 get_llm 의존성으로 받습니다. 테스트·CI는 가짜 LLM으로 바꿉니다 (실제 API 호출 없음, docs/ci-design.md).
- request_text v3 (ADR-017, PROPOSED): 추출 뒤 같은 LLM으로, 같은 문장을 공유하는 Action Item의 검색어만 나눕니다
  (app.action_items.request_text_v3). 실패하면 C0 규칙으로 돌아가고 요청 처리는 계속합니다. 응답 구조는 그대로이고,
  ACTION_ITEMS_EXTRACTED payload에 request_text_model·request_text_prompt_version·request_text_gpt_calls·
  request_text_fallbacks가 더해졌습니다 (contracts §6.1).
- 요청한 감사관 `auditor_id`는 필수입니다 (contracts §3.1, DB는 아직 NULL 허용 — 적용 순서 ①). 만든 Action Item마다
  그 감사관의 화면 번호(A-01)를 서버가 붙입니다. 감사관 명단 조회 `GET /audit-sessions/{id}/auditors`도 여기 있습니다.
"""

from __future__ import annotations

import uuid
from datetime import timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.action_items.extraction import PROMPT_VERSION, ExtractionError, StructuredLLM, extract_action_items
from app.action_items.request_text_v3 import build_request_texts_v3
from sqlalchemy import func, select

from app.api.action_items import add_with_display_no, ensure_business_actor, items_out
from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import NOT_FOUND, VALIDATION_ERROR, ApiError
from app.db.enums import ActionItemStatus as AIS
from app.db.models import ActionItem, AuditRequest, AuditSession, Auditor
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.session_guard import ensure_session_open

router = APIRouter(route_class=TransactionalRoute, tags=["audit-requests (유수환)"])

MAX_REQUEST_TEXT = 4000


class _Unavailable:
    """LLM을 만들 수 없을 때(키 없음·패키지 없음) 쓰는 자리표시. parse에서 ExtractionError를 냅니다."""

    model = "unavailable"

    def __init__(self, reason: str):
        self.reason = reason

    def parse(self, system, user, schema):
        raise ExtractionError(self.reason)


def get_llm() -> StructuredLLM:
    """요청마다 LLM 클라이언트. 만들 수 없으면 실패 자리표시를 돌려줘 요청 원문 저장은 계속합니다."""
    try:
        from app.action_items.openai_client import OpenAIStructuredLLM

        return OpenAIStructuredLLM()
    except Exception as exc:  # 키 없음(ExtractionError), openai 패키지 없음(ImportError) 등
        return _Unavailable(f"LLM을 사용할 수 없습니다: {exc}")


class AuditRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audit_session_id: uuid.UUID
    auditor_id: uuid.UUID  # 요청한 감사관 (Front Room에서 고름, contracts §3.1)
    raw_text: str = Field(min_length=1, max_length=MAX_REQUEST_TEXT)


def _auditor_out(a: Auditor) -> dict:
    return {"auditor_id": str(a.auditor_id), "audit_session_id": str(a.audit_session_id), "code": a.code, "name": a.name}


@router.get("/audit-sessions/{audit_session_id}/auditors")
def list_auditors(audit_session_id: uuid.UUID, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)):
    """감사관 명단 (contracts §3 "감사관 명단 조회", PROPOSED). code 순. MVP는 시드로만 등록합니다."""
    if db.get(AuditSession, audit_session_id) is None:
        raise ApiError(404, NOT_FOUND, f"감사 세션 {audit_session_id}이(가) 없습니다")
    rows = db.scalars(select(Auditor).where(Auditor.audit_session_id == audit_session_id).order_by(Auditor.code))
    return {"items": [_auditor_out(a) for a in rows]}


@router.get("/audit-requests")
def list_audit_requests(audit_session_id: uuid.UUID, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)):
    """등록한 감사 요청 목록 (받은 순). Front Room 대화에 등록한 요청을 다시 보여 줄 때 씁니다.

    대화 메시지 자체를 저장하는 API는 없습니다 (contracts §9). 서버에 남는 것은 '감사 요청으로 등록한' 원문입니다.
    """
    if db.get(AuditSession, audit_session_id) is None:
        raise ApiError(404, NOT_FOUND, f"감사 세션 {audit_session_id}이(가) 없습니다")
    counts = (
        select(ActionItem.audit_request_id, func.count().label("n"))
        .where(ActionItem.audit_session_id == audit_session_id)
        .group_by(ActionItem.audit_request_id)
        .subquery()
    )
    rows = db.execute(
        select(AuditRequest, Auditor.code, func.coalesce(counts.c.n, 0))
        .join(Auditor, Auditor.auditor_id == AuditRequest.auditor_id)
        .outerjoin(counts, counts.c.audit_request_id == AuditRequest.id)
        .where(AuditRequest.audit_session_id == audit_session_id)
        .order_by(AuditRequest.received_at, AuditRequest.id)
    ).all()
    return {"items": [
        {"audit_request_id": str(r.id), "audit_session_id": str(r.audit_session_id), "auditor_id": str(r.auditor_id),
         "auditor_code": code, "raw_text": r.raw_text, "received_by": r.received_by,
         "received_at": r.received_at.astimezone(timezone.utc).isoformat(), "action_item_count": n}
        for r, code, n in rows
    ]}  # fmt: skip


@router.post("/audit-requests", status_code=201)
def create_audit_request(
    body: AuditRequestIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
    llm: StructuredLLM = Depends(get_llm),
):
    ensure_business_actor(actor)  # ADMIN은 업무 행동 금지 (contracts §1) — LLM·DB 전에
    session = db.get(AuditSession, body.audit_session_id)
    if session is None:
        raise ApiError(404, NOT_FOUND, f"감사 세션 {body.audit_session_id}이(가) 없습니다")
    # 종료 뒤 변경 금지 (contracts §3.5) → 409 INVALID_STATE_TRANSITION + details.reason AUDIT_SESSION_CLOSED.
    # 다른 변경 API와 같은 공통 함수를 씁니다. 세션 행을 공유 잠금해서, 등록 도중 종료가 끼어들면 종료가 기다립니다.
    ensure_session_open(db, session.id)
    text = body.raw_text.strip()
    if not text:
        raise ApiError(422, VALIDATION_ERROR, "요청 원문이 비어 있습니다")
    auditor = db.get(Auditor, body.auditor_id)
    if auditor is None or auditor.audit_session_id != session.id:
        raise ApiError(422, VALIDATION_ERROR, "이 감사 세션의 감사관이 아닙니다", {"reason": "UNKNOWN_AUDITOR"})

    req = AuditRequest(audit_session_id=session.id, auditor_id=auditor.auditor_id, raw_text=text, received_by=actor.actor_id)
    db.add(req)
    db.flush()
    record_event(
        db, event_type=EventType.AUDIT_REQUEST_CREATED, actor=actor, entity_type="audit_request", entity_id=req.id,
        audit_session_id=session.id, payload={"raw_text": text, "auditor_id": auditor.auditor_id, "auditor_code": auditor.code},
    )  # fmt: skip

    model = getattr(llm, "model", "unknown")
    try:
        result = extract_action_items(text, llm)
    except ExtractionError as exc:
        record_event(
            db, event_type=EventType.ACTION_ITEMS_EXTRACTED, actor=actor, entity_type="audit_request", entity_id=req.id,
            audit_session_id=session.id,
            payload={"status": "FAILED", "model": model, "prompt_version": PROMPT_VERSION, "error": str(exc), "action_item_ids": []},
        )  # fmt: skip
        return {
            "audit_request_id": str(req.id),
            "action_items": [],
            "extraction": {"status": "FAILED", "message": f"자동 추출에 실패했습니다 — {exc}. Action Item을 직접 추가하세요.",
                           "model": model, "prompt_version": PROMPT_VERSION, "corrections": []},
        }  # fmt: skip

    # 자동 검색 입력 문장 (PROPOSED, contracts §3.1, ADR-017): 추출 결과(개수·유형·범위)는 그대로 두고 C0 Python 규칙으로 만든 뒤,
    # 같은 문장을 공유하는 항목만 같은 LLM으로 검색어를 나눔(검증 v1.1·재생성 1회·실패 시 C0). 실패해도 요청 처리는 계속합니다.
    # 만들지 못한 건은 NULL → 자동 검색이 막히고 직원이 DRAFT에서 직접 적음 (fail-closed)
    rt_result = build_request_texts_v3(text, result.items, llm)
    texts = rt_result.texts
    items = [
        ActionItem(
            audit_session_id=session.id, audit_request_id=req.id, title=x.title[:255], description=x.description,
            evidence_type_codes=list(x.evidence_type_codes), status=AIS.DRAFT.value, source="LLM",
            product_code=x.product_code, lot_code=x.lot_code, change_number=x.change_number, request_text=rt.text,
        )
        for x, rt in zip(result.items, texts)
    ]  # fmt: skip
    corrections = list(result.corrections) + [
        f"item{n}: request_text를 만들지 않음 ({rt.reason}) — 자동 검색 전에 직접 입력 필요"
        for n, rt in enumerate(texts, start=1) if rt.text is None
    ]  # fmt: skip
    for item in items:  # 추출 순서대로 A-01, A-02 …
        add_with_display_no(db, item, auditor.auditor_id)
    record_event(
        db, event_type=EventType.ACTION_ITEMS_EXTRACTED, actor=actor, entity_type="audit_request", entity_id=req.id,
        audit_session_id=session.id,
        payload={"status": "OK", "model": result.model, "prompt_version": result.prompt_version,
                 "corrections": corrections, "action_item_ids": [i.id for i in items],
                 "request_text_method": rt_result.method, "request_text_reasons": [rt.reason for rt in texts],
                 "request_text_model": rt_result.model, "request_text_prompt_version": rt_result.prompt_version,
                 "request_text_gpt_calls": rt_result.gpt_calls, "request_text_fallbacks": rt_result.fallbacks},
    )  # fmt: skip
    return {
        "audit_request_id": str(req.id),
        "action_items": items_out(db, items),
        "extraction": {"status": "OK", "message": None, "model": result.model, "prompt_version": result.prompt_version,
                       "corrections": corrections},
    }  # fmt: skip
