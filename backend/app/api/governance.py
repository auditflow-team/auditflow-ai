"""증빙·검증·Error Ticket·QA·공개 승인 API (담당: 신예림).

경로는 contracts §3의 PROPOSED 경로를 따릅니다. 처리 로직은 app.governance 모듈을 호출만 합니다.
- 요청 주체는 get_actor(MOCK, 헤더). 역할별 권한(ACL)은 역할 값이 TBD라 아직 검사하지 않습니다.
- 입력 모델은 모르는 필드를 거부합니다(extra="forbid"). 검색 점수 같은 값이 판정에 섞이지 않게 하기 위해서입니다 (contracts §5-B).
- commit은 TransactionalRoute가 응답 직전에 합니다.
"""

from __future__ import annotations

import uuid
from typing import Literal

from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.page_source import get_page_source
from app.db.models import Document, ErrorTicket, EvidenceSelection, ReleaseApproval
from app.governance import audit_session, evidence, file_access, precheck, presentation, qa_check, queries, release_gate, rule_engine, state_machine
from app.governance.actor_check import ActorRejected
from app.api.errors import ApiError, VALIDATION_ERROR
from app.governance.audit_trail import ActorContext, EventType, count_events, list_events, to_json_value
from app.governance.context_checker import PageSource

router = APIRouter(route_class=TransactionalRoute, tags=["governance (신예림)"])


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DocRefIn(_In):
    """contracts §1 DocRef."""

    document_id: uuid.UUID
    version: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)


class SelectEvidenceIn(_In):
    document: DocRefIn
    attached_manually: bool = False


class PrecheckIn(_In):
    """미리 검사 요청. 모르는 필드(검색 점수 등)는 422 — 점수가 판정에 섞이지 않게."""

    documents: list[DocRefIn] = Field(min_length=1, max_length=precheck.MAX_DOCUMENTS)


class ReasonIn(_In):
    reason: str = Field(min_length=1)


class SubmitEvidenceIn(_In):
    expected_row_version: int | None = None


class QaDecisionIn(_In):
    decision: Literal["APPROVE", "REJECT"]
    reason: str | None = None
    expected_row_version: int | None = None


class ProblemReportIn(_In):
    """담당자 문제 보고. 사유는 공백만 있으면 422."""

    reason: str = Field(min_length=1)
    document_id: uuid.UUID | None = None

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("사유가 비어 있습니다")
        return v


class TicketStatusIn(_In):
    to_status: str
    expected_row_version: int | None = None
    reason: str | None = None
    assigned_department: str | None = None


class CloseSessionIn(_In):
    """감사 종료. 미완료가 있으면 acknowledge_incomplete=true와 사유가 있어야 종료됨 (contracts §3.5)."""

    acknowledge_incomplete: bool = False
    reason: str | None = None


class ReleaseApprovalIn(_In):
    audit_session_id: uuid.UUID
    document: DocRefIn
    comment: str | None = None


def _selection_out(db: Session, s: EvidenceSelection) -> dict:
    doc = db.get(Document, s.document_id)
    return to_json_value({
        "action_item_id": s.action_item_id,
        "document": {"document_id": s.document_id, "version": s.document_version, "sha256": s.document_sha256},
        "status": s.status,
        "attached_manually": s.attached_manually,
        "exclusion_reason": s.exclusion_reason,
        "selected_by": s.selected_by,
        "title": doc.title if doc else None,
        "uploaded": bool(doc and (doc.raw_metadata or {}).get("source") == "UPLOAD"),  # 담당자 업로드 문서 표시 (2026-11-14)
    })  # fmt: skip


def _ticket_out(t: ErrorTicket) -> dict:
    return to_json_value({
        "id": t.id, "action_item_id": t.action_item_id, "document_id": t.document_id, "error_code": t.error_code,
        "severity": t.severity, "rule_id": t.rule_id, "status": t.status,
        "assigned_department": t.assigned_department, "row_version": t.row_version,
        # OTHER(사람이 만든 티켓)만 값이 있음, 나머지는 null (contracts §4.3)
        "created_stage": t.created_stage, "created_by": t.created_by, "ticket_reason": t.ticket_reason,
    })  # fmt: skip


def _approval_out(a: ReleaseApproval) -> dict:
    """contracts §3.2 응답 필드."""
    return to_json_value({
        "id": a.id,
        "document": {"document_id": a.document_id, "version": a.document_version, "sha256": a.document_sha256},
        "status": a.status, "approved_by": a.approved_by, "approved_at": a.approved_at,
        "revoked_by": a.revoked_by, "revoked_at": a.revoked_at,
    })  # fmt: skip


# ---------- 증빙 (contracts §3 "/api/v1/action-items/{id}/evidence...") ----------


@router.get("/action-items/{action_item_id}/evidence")
def get_evidence(action_item_id: uuid.UUID, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)) -> dict:
    """조회도 요청 주체 확인. 열린 티켓의 근거 문장은 검색 허용 범위 밖 문서면 가립니다 (queries.redact_tickets)."""
    return to_json_value(queries.redact_evidence_status(db, actor, queries.evidence_status(db, action_item_id)))


@router.post("/action-items/{action_item_id}/evidence", status_code=201)
def select_evidence(
    action_item_id: uuid.UUID,
    body: SelectEvidenceIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    d = body.document
    selection = evidence.select_evidence(
        db, action_item_id, rule_engine.DocRef(d.document_id, d.version, d.sha256),
        actor=actor, attached_manually=body.attached_manually,
    )  # fmt: skip
    return _selection_out(db, selection)


@router.post("/action-items/{action_item_id}/evidence/upload", status_code=201)
async def upload_evidence(
    action_item_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    """담당자 PDF 업로드 (2026-11-13). 본문 = PDF 바이트 그대로(Content-Type: application/pdf),
    파일 이름 = X-File-Name 헤더(URL 인코딩). 20MB까지. 저장 위치는 DOCUMENT_STORAGE_PATH/uploads."""
    if int(request.headers.get("content-length") or 0) > evidence.MAX_UPLOAD_BYTES:
        raise ApiError(413, VALIDATION_ERROR, "20MB보다 큰 파일은 올릴 수 없습니다", {"reason": "FILE_TOO_LARGE"})
    data = await request.body()
    try:
        files_dir = file_access.require_files_dir(file_access.configured_files_dir())
    except file_access.FileStoreUnavailable as exc:
        raise ApiError(503, "FILE_UNAVAILABLE", str(exc), {"reason": "FILE_STORE_NOT_CONFIGURED"}) from exc
    filename = unquote(request.headers.get("x-file-name") or "업로드 문서.pdf")
    selection = evidence.upload_evidence(db, action_item_id, data=data, filename=filename, actor=actor, files_dir=files_dir)
    return _selection_out(db, selection)


@router.post("/action-items/{action_item_id}/evidence/{document_id}/exclude")
def exclude_evidence(
    action_item_id: uuid.UUID,
    document_id: uuid.UUID,
    body: ReasonIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    return _selection_out(db, evidence.exclude_evidence(db, action_item_id, document_id, actor=actor, reason=body.reason))


@router.post("/action-items/{action_item_id}/evidence/submit")
def submit_evidence(
    action_item_id: uuid.UUID,
    body: SubmitEvidenceIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
    page_source: PageSource | None = Depends(get_page_source),
) -> dict:
    """제출 → 검증. 검증 실패는 API 오류가 아니라 정상 응답 안의 결과입니다 (contracts §2).

    필수 증빙은 Action Item의 요청 코드와 Required Evidence Matrix로 서버가 정합니다.
    호출자가 필수 기준을 보내 판정을 바꾸지 못하게, 요청으로 받지 않습니다.
    """
    result = evidence.submit_evidence(
        db, action_item_id, actor=actor, page_source=page_source, expected_row_version=body.expected_row_version,
    )  # fmt: skip
    return to_json_value(result)


@router.post("/action-items/{action_item_id}/evidence/precheck")
def precheck_evidence(
    action_item_id: uuid.UUID,
    body: PrecheckIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
    page_source: PageSource | None = Depends(get_page_source),
) -> dict:
    """미리 검사 (PROPOSED): 검색 Top 5 카드 배지용. **최종 판정이 아니며 아무것도 바꾸지 않습니다** (final=false).

    문서별 BLOCKING·WARNING·CLEAR. 필수 증빙(REQ) 검사는 하지 않습니다. 검색 허용 범위 밖·없는 문서가 섞이면
    어느 것인지 알려주지 않고 403입니다 (버전 판정보다 먼저 확인).
    """
    refs = [rule_engine.DocRef(d.document_id, d.version, d.sha256) for d in body.documents]
    try:
        result = precheck.precheck_documents(
            db, actor=actor, action_item_id=action_item_id, refs=refs, page_source=page_source
        )
    except (ActorRejected, precheck.PrecheckDenied) as exc:
        reason = exc.reason if isinstance(exc, ActorRejected) else "OUTSIDE_ACL_SCOPE"
        raise ApiError(403, "ACCESS_DENIED", "미리 검사할 권한이 없는 문서가 있습니다", {"reason": reason}) from exc
    except precheck.PrecheckInvalid as exc:
        raise ApiError(422, VALIDATION_ERROR, str(exc)) from exc
    return to_json_value(result)


# ---------- Error Ticket (contracts §3 "/api/v1/error-tickets...") ----------


@router.get("/error-tickets")
def list_error_tickets(
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
    audit_session_id: uuid.UUID | None = None,
    action_item_id: uuid.UUID | None = None,
    status: list[str] | None = Query(default=None),
    severity: list[str] | None = Query(default=None),
    assigned_department: str | None = None,
    open_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    page = queries.list_error_tickets(
        db, audit_session_id=audit_session_id, action_item_id=action_item_id, statuses=status,
        severities=severity, assigned_department=assigned_department, open_only=open_only,
        limit=limit, offset=offset,
    )  # fmt: skip
    return to_json_value(queries.redact_ticket_page(db, actor, page))  # 검색 허용 범위 밖 문서의 근거 문장은 가림


@router.post("/action-items/{action_item_id}/error-tickets", status_code=201)
def report_problem(
    action_item_id: uuid.UUID,
    body: ProblemReportIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    """담당자 '문제 보고'(사유 필수) → OTHER 티켓 (contracts §4.3 담당자 단계). 그 건의 담당자만, 제출 전에만."""
    ticket = state_machine.report_assignee_problem(
        db, action_item_id, reason=body.reason, actor=actor, document_id=body.document_id
    )
    return _ticket_out(ticket)


@router.post("/error-tickets/{ticket_id}/status")
def change_ticket_status(
    ticket_id: uuid.UUID,
    body: TicketStatusIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    ticket = state_machine.transition_error_ticket(
        db, ticket_id, body.to_status, actor=actor, expected_row_version=body.expected_row_version,
        reason=body.reason, assigned_department=body.assigned_department,
    )  # fmt: skip
    return _ticket_out(ticket)


# ---------- QA Review ----------


@router.get("/audit-sessions/{audit_session_id}/qa-review")
def qa_review_queue(
    audit_session_id: uuid.UUID, limit: int = 50, offset: int = 0, include_ready: bool = False,
    db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor),
) -> dict:
    page = queries.qa_review_queue(db, audit_session_id, limit=limit, offset=offset, include_ready=include_ready)
    return to_json_value(queries.redact_qa_page(db, actor, page))  # 경고 티켓 근거 문장도 같은 규칙


@router.post("/action-items/{action_item_id}/qa-decision")
def qa_decision(
    action_item_id: uuid.UUID,
    body: QaDecisionIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    """책임자 검토 승인(→ AUDIT_READY) / 반려(→ COLLECTING, 사유 필수). 그 건의 책임자(reviewer_id)만 (P6, ADR-011).

    AUDIT_READY는 외부 공개 승인이 아닙니다 (contracts §4.4). 공개 승인은 QA가 문서별로 따로 합니다.
    """
    item = state_machine.decide_review(
        db, action_item_id, approve=body.decision == "APPROVE", actor=actor,
        expected_row_version=body.expected_row_version, reason=body.reason,
    )  # fmt: skip
    return {"action_item_id": str(item.id), "status": item.status, "row_version": item.row_version}


@router.post("/action-items/{action_item_id}/qa-check")
def qa_check_decision(
    action_item_id: uuid.UUID,
    body: QaDecisionIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    """QA 검토 (2026-11-13): 책임자 승인 뒤(AUDIT_READY) QA가 승인(제출 증빙 전부 공개 승인 → 일정 수립) 또는
    Fail(사유 필수 → 공개 승인 무효화 · COLLECTING · QA 단계 OTHER 티켓). QA 역할만. app.governance.qa_check 참고."""
    try:
        item = qa_check.decide_qa(db, action_item_id, approve=body.decision == "APPROVE", actor=actor, reason=body.reason)
    except release_gate.OpenBlockingTickets as exc:  # 열린 BLOCKING 티켓이 있는 문서는 공개 승인 불가 (조건 A)
        details = {"reason": exc.reason, "error_ticket_ids": [str(t) for t in exc.ticket_ids]}
        raise ApiError(409, "INVALID_STATE_TRANSITION", str(exc), details) from exc
    return {"action_item_id": str(item.id), "status": item.status, "row_version": item.row_version,
            "qa_approved": qa_check.is_qa_approved(db, item)}  # fmt: skip


# ---------- QA Head 감사 종료 (contracts §3.5) ----------


@router.post("/audit-sessions/{audit_session_id}/close")
def close_session(
    audit_session_id: uuid.UUID,
    body: CloseSessionIn,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> dict:
    """QA_HEAD만. 미완료가 있는데 확인·사유가 없으면 409 + details.incomplete(action_item_id·display_no·status).

    종료 ≠ 공개 승인. 종료 뒤에도 조회·Audit Trail 조회·ZIP Export·공개 승인 무효화는 됩니다.
    """
    try:
        closed = audit_session.close_audit_session(
            db, audit_session_id, actor=actor, acknowledge_incomplete=body.acknowledge_incomplete, reason=body.reason
        )
    except audit_session.IncompleteSession as exc:
        raise ApiError(409, "INVALID_STATE_TRANSITION", str(exc), to_json_value({
            "reason": "INCOMPLETE_ITEMS", "incomplete": exc.incomplete, "open_error_ticket_ids": exc.open_error_ticket_ids,
        })) from exc  # fmt: skip
    return to_json_value({"audit_session_id": closed.id, "status": closed.status, "closed_by": closed.closed_by,
                          "closed_at": closed.closed_at})  # fmt: skip


# ---------- 공개 승인 · 무효화 (contracts §3.2) ----------


@router.post("/release-approvals", status_code=201)
def approve_release(body: ReleaseApprovalIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)) -> dict:
    d = body.document
    try:
        approval = release_gate.approve_release(
            db, audit_session_id=body.audit_session_id, document=release_gate.DocRef(d.document_id, d.version, d.sha256),
            actor=actor, comment=body.comment,
        )  # fmt: skip
    except release_gate.OpenBlockingTickets as exc:  # [조건 A, 2026-11-11 세 명 합의]
        details = {"reason": exc.reason, "error_ticket_ids": [str(t) for t in exc.ticket_ids]}
        raise ApiError(409, "INVALID_STATE_TRANSITION", str(exc), details) from exc
    return _approval_out(approval)


@router.post("/release-approvals/{approval_id}/revoke")
def revoke_release(
    approval_id: uuid.UUID, body: ReasonIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
) -> dict:
    return _approval_out(release_gate.revoke_release_approval(db, approval_id, actor=actor, reason=body.reason))


# ---------- 문서 파일 내부 열람 (contracts §3 "문서 파일 열람", §6.1) ----------


@router.get("/documents/{document_id}/file", response_class=Response)
def view_document_file(
    document_id: uuid.UUID,
    action_item_id: uuid.UUID,
    version: str = Query(min_length=1),
    sha256: str = Query(min_length=64, max_length=64),
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> Response:
    """Back Room 내부 열람용 PDF. 외부 공개(Front Room 제시)가 아닙니다 — 그것은 '문서 제시' API(§5-G).

    ACL(검색과 같은 범위) → 버전·해시 → 실제 파일 해시를 확인하고 DOCUMENT_VIEWED를 남긴 뒤 바이트를 돌려줍니다.
    ACL로 막히면 ACCESS_DENIED 기록을 commit한 뒤 403을 냅니다 (예외 응답에서는 자동 commit이 없어서).
    """
    ref = release_gate.DocRef(document_id, version, sha256)
    try:
        f = file_access.open_document_file(
            db, actor=actor, action_item_id=action_item_id, ref=ref, files_dir=file_access.configured_files_dir()
        )
    except file_access.AccessDenied as exc:
        db.commit()
        raise ApiError(403, "ACCESS_DENIED", "이 문서를 열람할 권한이 없습니다", {"reason": str(exc).split(":")[0]}) from exc
    except file_access.FileStoreUnavailable as exc:
        raise ApiError(503, "FILE_UNAVAILABLE", str(exc), {"reason": "FILE_STORE_NOT_CONFIGURED"}) from exc
    return _pdf_response(f)


def _pdf_response(f: file_access.DocumentFile) -> Response:
    return Response(
        content=f.content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(f.file_name)}",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---------- Front Room 문서 제시 (contracts §5-G) ----------


@router.get("/document-presentations/{document_id}/file", response_class=Response)
def present_document(
    document_id: uuid.UUID,
    audit_session_id: uuid.UUID,
    action_item_id: uuid.UUID,
    version: str = Query(min_length=1),
    sha256: str = Query(min_length=64, max_length=64),
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),
) -> Response:
    """Front Room에서 감독관에게 보여줄 PDF (외부 공개). 요청마다 Release Gate를 다시 판정합니다.

    막히면 Release Gate 판정·ACCESS_DENIED 기록을 commit한 뒤 403(details.reason = §5-C 제외 사유 등)을 냅니다.
    """
    ref = release_gate.DocRef(document_id, version, sha256)
    try:
        f = presentation.present_document(
            db, actor=actor, audit_session_id=audit_session_id, action_item_id=action_item_id, ref=ref,
            files_dir=file_access.configured_files_dir(),
        )  # fmt: skip
    except presentation.PresentationBlocked as exc:
        db.commit()
        raise ApiError(403, "ACCESS_DENIED", "이 문서는 지금 외부에 제시할 수 없습니다", {"reason": exc.reason}) from exc
    except file_access.FileStoreUnavailable as exc:
        raise ApiError(503, "FILE_UNAVAILABLE", str(exc), {"reason": "FILE_STORE_NOT_CONFIGURED"}) from exc
    return _pdf_response(f)


# ---------- Audit Trail 조회 (contracts §3 "Audit Trail 조회", §6) ----------


@router.get("/audit-events")
def get_audit_events(
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_actor),  # 조회도 요청 주체 확인 (#88에서 빠졌던 조회 경로)
    audit_session_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    event_type: list[str] | None = Query(default=None),
    order: Literal["newest", "oldest"] = "newest",
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """중요 작업 이력 목록 (읽기 전용, contracts §2 목록 형식). 기록을 바꾸는 경로는 없습니다 (append-only, §6.3).

    역할별 조회 권한은 역할 값이 TBD라 아직 검사하지 않습니다.
    """
    if not 1 <= limit <= 500 or offset < 0:
        raise ApiError(422, VALIDATION_ERROR, "limit은 1~500, offset은 0 이상이어야 합니다")
    try:
        types = [EventType(t) for t in event_type] if event_type else None
    except ValueError as exc:
        raise ApiError(422, VALIDATION_ERROR, f"contracts §6.1에 없는 이벤트입니다: {exc}") from exc
    filters = dict(audit_session_id=audit_session_id, entity_type=entity_type, entity_id=entity_id, event_types=types)
    events = list_events(db, **filters, newest_first=order == "newest", limit=limit, offset=offset)
    return to_json_value({
        "items": [
            {
                "id": e.id, "event_type": e.event_type,
                "actor": {"actor_id": e.actor_id, "role": e.actor_role, "department_code": e.actor_department_code},
                "audit_session_id": e.audit_session_id, "entity_type": e.entity_type, "entity_id": e.entity_id,
                "payload": e.payload, "occurred_at": e.occurred_at,
            }
            for e in events
        ],
        "total": count_events(db, **filters),
        "limit": limit,
        "offset": offset,
    })  # fmt: skip

