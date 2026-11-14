"""QA 검토 단계 (2026-11-13, 팀 확인 — 유수환 결정).

흐름: 책임자 승인(AUDIT_READY) → **QA 검토** → QA 승인 → 일정 수립 → 감사 대기 → Front Room Pass/Fail.
DB 상태 값은 늘리지 않습니다. "QA 승인됨" = AUDIT_READY이고 **이 건에 QA가 직접 승인한 기록**(action_items.qa_approved_by·at)이
있고 제출 증빙이 모두 이 세션에서 공개 승인(ACTIVE)된 것. 같은 문서라도 질문이 다르면 QA가 그 건을 직접 봐야 하므로,
다른 건의 QA 승인으로 문서가 공개 승인됐다고 이 건이 QA 승인되지는 않습니다 (2026-11-14, 유수환 결정). 기록은 감사 대기를
떠나면 상태 머신이 비웁니다.

- QA 승인: 제출 증빙마다 공개 승인(approve_release, Release Gate 조건 그대로 — 열린 BLOCKING 티켓이면 409).
  ZIP 전에 문서별 공개 승인을 따로 받지 않게 한 번에 처리합니다. QA가 만든 OTHER 티켓 중 RECHECK인 것은 RESOLVED.
- QA Fail: 사유 필수. 이 건 문서의 유효한 공개 승인을 무효화하고 AUDIT_READY → COLLECTING(확정 일정이 있으면 409),
  QA 단계 OTHER 티켓 1건 (담당자가 고쳐 RECHECK → 다시 제출 → 책임자 승인 → QA가 다시 판단).
  단, 공개 승인은 세션 안 DocRef 단위라 다른 건과 같이 쓰입니다. 같은 문서를 제출한 **다른 건이 QA 승인 상태**면 그 문서의
  승인은 무효화하지 않고 남깁니다 — 그 건의 QA 승인·일정이 모르게 풀리지 않게 (2026-11-14, 신예림·유수환 확인).
  남긴 문서는 QA_REVIEW_DECIDED.payload.approvals_kept에 기록합니다. Fail은 이 건에만(상태·티켓·기록).
- 둘 다 QA 역할만, QA_REVIEW_DECIDED(stage=QA)를 남깁니다.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus as AIS
from app.db.enums import ErrorTicketStatus as ETS
from app.db.enums import EvidenceSelectionStatus as ESS
from app.db.enums import ReleaseApprovalStatus, Role, TicketCreatedStage
from app.db.models import ActionItem, EvidenceSelection, ReleaseApproval
from app.governance.actor_check import require_role
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.release_gate import DocRef, approve_release, revoke_release_approval
from app.governance.session_guard import ensure_session_open
from app.governance.state_machine import (
    InvalidTransition,
    NotFound,
    create_other_ticket,
    other_tickets,
    transition_action_item,
    transition_error_ticket,
)


def _submitted(session: Session, item_id: uuid.UUID) -> list[DocRef]:
    rows = session.scalars(
        select(EvidenceSelection).where(
            EvidenceSelection.action_item_id == item_id, EvidenceSelection.status == ESS.SUBMITTED.value
        ).order_by(EvidenceSelection.created_at, EvidenceSelection.id)
    )  # fmt: skip
    return [DocRef(s.document_id, s.document_version, s.document_sha256) for s in rows]


def _active_approvals(session: Session, item: ActionItem, refs: list[DocRef]) -> dict[DocRef, ReleaseApproval]:
    out: dict[DocRef, ReleaseApproval] = {}
    for ref in refs:
        row = session.scalar(select(ReleaseApproval).where(
            ReleaseApproval.audit_session_id == item.audit_session_id, ReleaseApproval.document_id == ref.document_id,
            ReleaseApproval.document_version == ref.version, ReleaseApproval.document_sha256 == ref.sha256,
            ReleaseApproval.status == ReleaseApprovalStatus.ACTIVE.value,
        ))  # fmt: skip
        if row is not None:
            out[ref] = row
    return out


def is_qa_approved(session: Session, item: ActionItem) -> bool:
    """AUDIT_READY + 이 건의 QA 승인 기록 + 제출 증빙이 있고 모두 공개 승인됨 = QA 승인됨 (일정 배치·문서 공유 판단 조건)."""
    if item.status != AIS.AUDIT_READY.value or item.qa_approved_at is None:
        return False
    refs = _submitted(session, item.id)
    return bool(refs) and len(_active_approvals(session, item, refs)) == len(refs)


def _qa_approved_items_using(session: Session, item: ActionItem, ref: DocRef) -> list[uuid.UUID]:
    """같은 세션에서 이 DocRef를 제출했고 지금 QA 승인 상태인 다른 Action Item (QA Fail 때 공유 승인 보존 판단)."""
    others = session.scalars(
        select(ActionItem).join(EvidenceSelection, EvidenceSelection.action_item_id == ActionItem.id).where(
            ActionItem.audit_session_id == item.audit_session_id, ActionItem.id != item.id,
            EvidenceSelection.status == ESS.SUBMITTED.value, EvidenceSelection.document_id == ref.document_id,
            EvidenceSelection.document_version == ref.version, EvidenceSelection.document_sha256 == ref.sha256,
        ).order_by(ActionItem.id)
    ).unique()  # fmt: skip
    return [o.id for o in others if is_qa_approved(session, o)]


def decide_qa(
    session: Session, action_item_id: uuid.UUID, *, approve: bool, actor: ActorContext, reason: str | None = None
) -> ActionItem:
    require_role(actor, Role.QA)
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    ensure_session_open(session, item.audit_session_id)
    if item.status != AIS.AUDIT_READY.value:
        raise InvalidTransition(f"QA 검토는 책임자 승인 뒤(AUDIT_READY)에만 할 수 있습니다 (현재 {item.status})")
    if not approve and not (reason and reason.strip()):
        raise InvalidTransition("QA Fail에는 사유가 필요합니다")
    refs = _submitted(session, item.id)
    if approve and not refs:
        raise InvalidTransition("제출된 증빙이 없어 QA 승인할 수 없습니다")
    active = _active_approvals(session, item, refs)
    approvals_kept: list[dict] = []

    for ticket in other_tickets(session, item.id, TicketCreatedStage.QA, ETS.RECHECK):
        transition_error_ticket(session, ticket.id, ETS.RESOLVED if approve else ETS.FIX_IN_PROGRESS, actor=actor,
                                reason="QA 승인" if approve else reason)  # fmt: skip
    if approve:
        for ref in refs:
            if ref not in active:
                approve_release(session, audit_session_id=item.audit_session_id, document=ref, actor=actor, comment="QA 승인")
        if item.qa_approved_at is None:  # 이 건에 QA가 직접 승인한 기록 (이미 있으면 처음 승인 그대로)
            item.qa_approved_by = actor.actor_id
            item.qa_approved_at = func.now()
            session.flush()
    else:
        # 다른 건의 QA 승인을 먼저 모두 판단한 뒤 무효화 (무효화가 다음 문서 판단에 영향을 주지 않게)
        shared = {ref: _qa_approved_items_using(session, item, ref) for ref in active}
        for ref, row in active.items():
            if shared[ref]:
                approvals_kept.append({"document": ref, "qa_approved_items": shared[ref]})
                continue
            revoke_release_approval(session, row.id, actor=actor, reason=f"QA Fail: {reason}")
        item = transition_action_item(session, item.id, AIS.COLLECTING, actor=actor, reason=reason)
        create_other_ticket(session, action_item_id=item.id, stage=TicketCreatedStage.QA, reason=reason, actor=actor)
    record_event(
        session, event_type=EventType.QA_REVIEW_DECIDED, actor=actor, entity_type="action_item", entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={"stage": "QA", "decision": "APPROVED" if approve else "REJECTED", "reason": reason,
                 "documents": refs, **({} if approve else {"approvals_kept": approvals_kept})},
    )  # fmt: skip
    return item
