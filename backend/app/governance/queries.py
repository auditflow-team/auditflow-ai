"""화면용 조회 함수 — Error List · 증빙 패널 · QA Review (담당: 신예림).

읽기 전용입니다. 상태를 바꾸지 않고 Audit Trail도 기록하지 않습니다.
(파일 본문 열람은 DOCUMENT_VIEWED 기록 대상이지만, 여기서는 메타데이터·상태만 돌려줍니다.)

API 계층이 생기면 이 함수 결과를 그대로 JSON으로 바꿔 응답합니다 (audit_trail.to_json_value).
목록은 contracts §2 형식 {items, total, limit, offset}을 따릅니다.
ACL(누가 무엇을 볼 수 있는지)은 역할 값이 TBD라 아직 적용하지 않습니다 — API 단계에서 추가합니다.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Generic, TypeVar

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus as AIS
from app.db.enums import ErrorTicketStatus as ETS
from app.db.enums import EvidenceSelectionStatus as ESS
from app.db.enums import ReleaseApprovalStatus, Severity
from app.db.models import ActionItem, AuditEvent, Document, ErrorTicket, EvidenceSelection, ReleaseApproval
from app.governance.acl import readable_document_ids
from app.governance.audit_trail import EventType
from app.governance.rule_engine import DocRef
from app.governance.state_machine import OPEN_TICKET_STATUSES, NotFound

T = TypeVar("T")
MAX_LIMIT = 500


class QueryError(ValueError):
    """잘못된 조회 조건 → API에서 422."""


@dataclass(frozen=True)
class Page(Generic[T]):
    """contracts §2 목록 응답."""

    items: tuple[T, ...]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True)
class TicketView:
    id: uuid.UUID
    action_item_id: uuid.UUID
    document_id: uuid.UUID | None
    error_code: str
    severity: str
    rule_id: str
    rule_set_version: str
    message: str
    status: str
    assigned_department: str | None
    row_version: int  # 상태 변경 요청 때 expected_row_version으로 다시 보냄
    created_at: datetime
    # OTHER(사람이 만든 티켓)만 값이 있음 (contracts §4.3)
    created_stage: str | None = None
    created_by: str | None = None
    ticket_reason: str | None = None


@dataclass(frozen=True)
class SelectionView:
    document: DocRef
    status: str
    attached_manually: bool
    exclusion_reason: str | None
    selected_by: str
    title: str | None = None  # 문서 제목 (표시용). 검색 후보가 비워져도 화면에 이름을 보이려고 넣음


@dataclass(frozen=True)
class ValidationSummary:
    """가장 최근 VALIDATION_RUN 기록 요약."""

    passed: bool
    rule_set_version: str
    error_codes: tuple[str, ...]
    context_check_status: str | None
    validated_at: str


@dataclass(frozen=True)
class EvidenceStatusView:
    """증빙 패널: Action Item 하나의 증빙·티켓·최근 검증."""

    action_item_id: uuid.UUID
    status: str
    row_version: int
    selections: tuple[SelectionView, ...]
    open_tickets: tuple[TicketView, ...]
    latest_validation: ValidationSummary | None


@dataclass(frozen=True)
class QaReviewItem:
    """QA Review 대기 항목. 공개 승인 상태는 문서(DocRef)별로 따로 보여 줍니다 (AUDIT_READY ≠ 공개 승인)."""

    action_item_id: uuid.UUID
    title: str
    row_version: int
    submitted: tuple[DocRef, ...]
    warnings: tuple[TicketView, ...]  # 막지는 않지만 QA가 확인해야 하는 WARNING 티켓
    release_status: dict[str, str]  # document_id → ACTIVE / REVOKED / NONE
    active_approval_ids: dict[str, str]  # document_id → 유효한(ACTIVE) 공개 승인 ID (무효화 요청에 씀)
    latest_validation: ValidationSummary | None
    # 이 건의 QA 승인 여부 (2026-11-16, 마이그레이션 9d4f7b2e6c18 건별 기록): qa_check.is_qa_approved와 같은 조건.
    # 문서 공개 승인(release_status)만으로 추정하지 않음 — 같은 문서를 다른 건이 QA 승인해도 이 건은 QA 승인 전일 수 있음
    qa_approved: bool = False


def release_status_of(statuses: Iterable[str]) -> str:
    """같은 DocRef의 승인 행들 → 표시할 상태. 하나라도 ACTIVE면 ACTIVE (무효화 후 재승인), 없으면 NONE."""
    statuses = list(statuses)
    if ReleaseApprovalStatus.ACTIVE.value in statuses:
        return ReleaseApprovalStatus.ACTIVE.value
    return ReleaseApprovalStatus.REVOKED.value if statuses else "NONE"


def _check_page(limit: int, offset: int) -> None:
    if not 1 <= limit <= MAX_LIMIT:
        raise QueryError(f"limit은 1~{MAX_LIMIT} 사이여야 합니다")
    if offset < 0:
        raise QueryError("offset은 0 이상이어야 합니다")


def _ticket_view(t: ErrorTicket) -> TicketView:
    return TicketView(
        t.id, t.action_item_id, t.document_id, t.error_code, t.severity, t.rule_id, t.rule_set_version,
        t.message, t.status, t.assigned_department, t.row_version, t.created_at,
        t.created_stage, t.created_by, t.ticket_reason,
    )  # fmt: skip


def _values(enum_cls, values: Iterable[str] | None, name: str) -> list[str] | None:
    if values is None:
        return None
    out = []
    for v in values:
        try:
            out.append(enum_cls(v).value)
        except ValueError as exc:
            raise QueryError(f"{name} 값이 아닙니다: {v!r}") from exc
    return out


# ---------------------------------------------------------------------------
# Error List
# ---------------------------------------------------------------------------


def list_error_tickets(
    session: Session,
    *,
    audit_session_id: uuid.UUID | None = None,
    action_item_id: uuid.UUID | None = None,
    statuses: Iterable[str] | None = None,
    severities: Iterable[str] | None = None,
    assigned_department: str | None = None,
    open_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> Page[TicketView]:
    """Error Ticket 목록. 막는 오류(BLOCKING)가 먼저, 같은 심각도에서는 오래된 것부터 보여 줍니다."""
    _check_page(limit, offset)
    status_values = _values(ETS, statuses, "Error Ticket 상태")
    severity_values = _values(Severity, severities, "심각도")

    stmt = select(ErrorTicket)
    if audit_session_id is not None:
        stmt = stmt.join(ActionItem, ActionItem.id == ErrorTicket.action_item_id).where(
            ActionItem.audit_session_id == audit_session_id
        )
    if action_item_id is not None:
        stmt = stmt.where(ErrorTicket.action_item_id == action_item_id)
    if status_values is not None:
        stmt = stmt.where(ErrorTicket.status.in_(status_values))
    if open_only:
        stmt = stmt.where(ErrorTicket.status.in_([s.value for s in OPEN_TICKET_STATUSES]))
    if severity_values is not None:
        stmt = stmt.where(ErrorTicket.severity.in_(severity_values))
    if assigned_department is not None:
        stmt = stmt.where(ErrorTicket.assigned_department == assigned_department)

    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    blocking_first = (ErrorTicket.severity != Severity.BLOCKING.value).asc()
    rows = session.scalars(
        stmt.order_by(blocking_first, ErrorTicket.created_at, ErrorTicket.id).limit(limit).offset(offset)
    )
    return Page(tuple(_ticket_view(t) for t in rows), total, limit, offset)


# ---------------------------------------------------------------------------
# 증빙 패널 · QA Review
# ---------------------------------------------------------------------------


def _latest_validations(session: Session, item_ids: list[uuid.UUID]) -> dict[str, ValidationSummary]:
    """Action Item별 가장 최근 VALIDATION_RUN 기록 (Audit Trail에서 읽음)."""
    if not item_ids:
        return {}
    latest_ids = (
        select(func.max(AuditEvent.id))
        .where(
            AuditEvent.event_type == EventType.VALIDATION_RUN.value,
            AuditEvent.entity_type == "action_item",
            AuditEvent.entity_id.in_([str(i) for i in item_ids]),
        )
        .group_by(AuditEvent.entity_id)
    )
    out = {}
    for e in session.scalars(select(AuditEvent).where(AuditEvent.id.in_(latest_ids))):
        p: dict[str, Any] = e.payload
        out[e.entity_id] = ValidationSummary(
            passed=bool(p.get("passed")),
            rule_set_version=p.get("rule_set_version", ""),
            error_codes=tuple(sorted({f["error_code"] for f in p.get("findings", [])})),
            context_check_status=(p.get("context_check") or {}).get("status"),
            validated_at=p.get("validated_at", ""),
        )
    return out


def _open_tickets(session: Session, item_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ErrorTicket]]:
    out: dict[uuid.UUID, list[ErrorTicket]] = {i: [] for i in item_ids}
    if item_ids:
        for t in session.scalars(
            select(ErrorTicket)
            .where(
                ErrorTicket.action_item_id.in_(item_ids),
                ErrorTicket.status.in_([s.value for s in OPEN_TICKET_STATUSES]),
            )
            .order_by(ErrorTicket.created_at, ErrorTicket.id)
        ):
            out[t.action_item_id].append(t)
    return out


def evidence_status(session: Session, action_item_id: uuid.UUID) -> EvidenceStatusView:
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    selections = session.execute(
        select(EvidenceSelection, Document.title)
        .join(Document, Document.id == EvidenceSelection.document_id)
        .where(EvidenceSelection.action_item_id == action_item_id)
        .order_by(EvidenceSelection.created_at, EvidenceSelection.id)
    )
    return EvidenceStatusView(
        action_item_id=item.id,
        status=item.status,
        row_version=item.row_version,
        selections=tuple(
            SelectionView(
                DocRef(s.document_id, s.document_version, s.document_sha256),
                s.status, s.attached_manually, s.exclusion_reason, s.selected_by, title,
            )  # fmt: skip
            for s, title in selections
        ),
        open_tickets=tuple(_ticket_view(t) for t in _open_tickets(session, [item.id])[item.id]),
        latest_validation=_latest_validations(session, [item.id]).get(str(item.id)),
    )


def _qa_approved(item: ActionItem, refs: list[DocRef], active_ids: dict[tuple, str]) -> bool:
    """qa_check.is_qa_approved와 같은 조건 (순환 import를 피해 여기서 계산): 감사 대기 + 이 건의 QA 승인 기록
    + 제출 증빙이 있고 모두 이 세션에서 공개 승인(ACTIVE)."""
    return (
        item.status == AIS.AUDIT_READY.value
        and item.qa_approved_at is not None
        and bool(refs)
        and all((r.document_id, r.version, r.sha256) in active_ids for r in refs)
    )


def qa_review_queue(
    session: Session, audit_session_id: uuid.UUID, *, limit: int = 50, offset: int = 0, include_ready: bool = False
) -> Page[QaReviewItem]:
    """QA_REVIEW 상태 Action Item 목록 (오래된 것부터).

    include_ready=True면 AUDIT_READY 건도 함께 — 감사 대기 건의 문서별 공개 승인 상태를 화면에 보여 주려고 (2026-11-13).
    """
    _check_page(limit, offset)
    statuses = (AIS.QA_REVIEW.value, AIS.AUDIT_READY.value) if include_ready else (AIS.QA_REVIEW.value,)
    base = select(ActionItem).where(
        ActionItem.audit_session_id == audit_session_id, ActionItem.status.in_(statuses)
    )
    total = session.scalar(select(func.count()).select_from(base.subquery()))
    items = list(session.scalars(base.order_by(ActionItem.updated_at, ActionItem.id).limit(limit).offset(offset)))
    ids = [i.id for i in items]

    submitted: dict[uuid.UUID, list[DocRef]] = {i: [] for i in ids}
    if ids:
        for s in session.scalars(
            select(EvidenceSelection)
            .where(EvidenceSelection.action_item_id.in_(ids), EvidenceSelection.status == ESS.SUBMITTED.value)
            .order_by(EvidenceSelection.created_at, EvidenceSelection.id)
        ):
            submitted[s.action_item_id].append(DocRef(s.document_id, s.document_version, s.document_sha256))

    doc_ids = {r.document_id for refs in submitted.values() for r in refs}
    approvals: dict[tuple, list[str]] = {}
    active_ids: dict[tuple, str] = {}
    if doc_ids:
        for a in session.scalars(
            select(ReleaseApproval).where(
                ReleaseApproval.audit_session_id == audit_session_id, ReleaseApproval.document_id.in_(doc_ids)
            )
        ):
            key = (a.document_id, a.document_version, a.document_sha256)
            approvals.setdefault(key, []).append(a.status)
            if a.status == ReleaseApprovalStatus.ACTIVE.value:
                active_ids[key] = str(a.id)

    tickets = _open_tickets(session, ids)
    validations = _latest_validations(session, ids)
    return Page(
        tuple(
            QaReviewItem(
                action_item_id=i.id,
                title=i.title,
                row_version=i.row_version,
                submitted=tuple(submitted[i.id]),
                warnings=tuple(_ticket_view(t) for t in tickets[i.id] if t.severity == Severity.WARNING.value),
                release_status={
                    str(r.document_id): release_status_of(approvals.get((r.document_id, r.version, r.sha256), []))
                    for r in submitted[i.id]
                },
                active_approval_ids={
                    str(r.document_id): active_ids[(r.document_id, r.version, r.sha256)]
                    for r in submitted[i.id]
                    if (r.document_id, r.version, r.sha256) in active_ids
                },
                latest_validation=validations.get(str(i.id)),
                qa_approved=_qa_approved(i, submitted[i.id], active_ids),
            )
            for i in items
        ),
        total,
        limit,
        offset,
    )


# ---------------------------------------------------------------------------
# 응답 가리기: 볼 수 없는 문서의 근거 문장
# ---------------------------------------------------------------------------

REDACTED_MESSAGE = "검색 허용 범위 밖 문서라 근거 문장을 표시하지 않습니다"


def redact_tickets(session: Session, actor, tickets) -> tuple[TicketView, ...]:
    """티켓 메시지에는 본문 일부(근거 문장)가 들어갈 수 있으므로, 요청한 사람의 검색 허용 범위 밖 문서에 걸린 티켓은
    message만 가립니다. 오류 코드·상태 등 나머지는 그대로 둡니다 (화면 흐름 유지). 문서 없는 티켓은 그대로.
    """
    tickets = tuple(tickets)
    readable = readable_document_ids(session, actor, {t.document_id for t in tickets})
    return tuple(
        t if t.document_id is None or t.document_id in readable else replace(t, message=REDACTED_MESSAGE)
        for t in tickets
    )


def redact_evidence_status(session: Session, actor, view: "EvidenceStatusView") -> "EvidenceStatusView":
    return replace(view, open_tickets=redact_tickets(session, actor, view.open_tickets))


def redact_qa_page(session: Session, actor, page: "Page") -> "Page":
    return replace(page, items=tuple(replace(i, warnings=redact_tickets(session, actor, i.warnings)) for i in page.items))


def redact_ticket_page(session: Session, actor, page: "Page") -> "Page":
    return replace(page, items=redact_tickets(session, actor, page.items))
