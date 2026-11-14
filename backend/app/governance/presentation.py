"""Front Room 문서 제시 (담당: 신예림). contracts §5-G, §6.1 DOCUMENT_PRESENTED.

Front Room에서 감독관에게 PDF를 보여주는 것도 **외부 공개**입니다 (contracts §0-9).
그래서 내부 열람(file_access)과 달리 **요청마다 Release Gate를 다시 판정**합니다. 이전 판정을 재사용하지 않습니다.
2026-11-14 (ADR-015 대체, 유수환 결정): QA 검토 단계(ADR-018)에서 QA 승인 때 제출 증빙의 공개 승인이 함께 만들어지므로,
제시도 ZIP과 같이 **Release Gate의 QA 공개 승인까지** 확인합니다 (흐름: QA 승인 → 일정 → Front Room).
(2026-11-12~11-14에는 공개 승인 없이 제시했습니다 — ADR-015.)
Front Room 화면(유수환)은 Release Gate를 직접 부르지 않고 이 함수(API)만 부릅니다 — 공개 판단을 한 곳에만 둡니다.

판정 순서 (앞에서 막히면 뒤는 보지 않음)
1. Action Item이 있고 요청한 감사 세션의 것인지   → NotFound (404) / ReleaseError (422)
2. Action Item이 AUDIT_READY인지                → InvalidStateTransition (409)    [PROPOSED]
3. 문서가 그 Action Item에 **제출된 증빙**(DocRef 일치)인지 → PresentationBlocked NOT_SUBMITTED_EVIDENCE [PROPOSED]
4. 파일 저장 위치 설정                          → FileStoreUnavailable (503)
5. Release Gate 재판정 (파일 해시·QA 공개 승인 포함, RELEASE_GATE_EVALUATED 기록) → 제외되면 PresentationBlocked(§5-C 사유)
6. 파일을 읽고 바이트 해시를 다시 확인 → 그 바이트를 돌려줌
7. DOCUMENT_PRESENTED 기록

막히면 ACCESS_DENIED를 기록합니다 (호출자가 commit해야 남음). 제시에는 AUDIT_READY(책임자 검토 통과) + 제출 증빙 +
5번(등록·공개 등급·버전·해시·파일 해시·QA 공개 승인)이 기준입니다. 공개 기준은 ZIP과 같습니다.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus, EvidenceSelectionStatus
from app.db.models import ActionItem, Document, EvidenceSelection
from app.governance.actor_check import ensure_document_access
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.file_access import DocumentFile, read_verified_bytes, require_files_dir
from app.governance.release_gate import (
    DocRef,
    InvalidStateTransition,
    NotFound,
    ReleaseError,
    evaluate_release_gate,
)

NOT_SUBMITTED_EVIDENCE = "NOT_SUBMITTED_EVIDENCE"


class PresentationBlocked(Exception):
    """제시할 수 없음. reason은 §5-C 제외 사유 또는 NOT_SUBMITTED_EVIDENCE. ACCESS_DENIED가 세션에 추가된 상태."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _block(session: Session, actor: ActorContext, item: ActionItem, ref: DocRef, reason: str) -> PresentationBlocked:
    record_event(
        session, event_type=EventType.ACCESS_DENIED, actor=actor, entity_type="document",
        entity_id=ref.document_id, audit_session_id=item.audit_session_id,
        payload={"action": "DOCUMENT_PRESENT", "document": ref, "action_item_id": item.id, "reason": reason},
    )  # fmt: skip
    return PresentationBlocked(reason)


def _is_submitted(session: Session, item_id: uuid.UUID, ref: DocRef) -> bool:
    row = session.scalar(
        select(EvidenceSelection).where(
            EvidenceSelection.action_item_id == item_id,
            EvidenceSelection.document_id == ref.document_id,
            EvidenceSelection.document_version == ref.version,
            EvidenceSelection.document_sha256 == ref.sha256,
            EvidenceSelection.status == EvidenceSelectionStatus.SUBMITTED.value,
        )
    )
    return row is not None


def present_document(
    session: Session,
    *,
    actor: ActorContext,
    audit_session_id: uuid.UUID,
    action_item_id: uuid.UUID,
    ref: DocRef,
    files_dir: Path | None,
) -> DocumentFile:
    ensure_document_access(actor)  # ADMIN은 문서 권한 없음 (조회 전에 확인)
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    if item.audit_session_id != audit_session_id:
        raise ReleaseError("audit_session_id가 Action Item의 감사 세션과 다릅니다")
    if item.status != ActionItemStatus.AUDIT_READY.value:
        raise InvalidStateTransition(f"Action Item이 {item.status} 상태라 Front Room에서 제시할 수 없습니다 (AUDIT_READY만)")
    if not _is_submitted(session, item.id, ref):
        raise _block(session, actor, item, ref, NOT_SUBMITTED_EVIDENCE)
    files_dir = require_files_dir(files_dir)

    gate = evaluate_release_gate(session, audit_session_id=audit_session_id, candidates=[ref], actor=actor,
                                 files_dir=files_dir)  # fmt: skip — QA 공개 승인 포함 (2026-11-14, ADR-015 대체)
    if ref not in gate.allowed:
        [excluded] = [e for e in gate.excluded if e.document == ref]
        raise _block(session, actor, item, ref, excluded.reason_code.value)

    doc = session.get(Document, ref.document_id)
    content = read_verified_bytes(files_dir, doc)  # 판정 뒤 파일이 바뀌었으면 여기서 막힘
    record_event(
        session, event_type=EventType.DOCUMENT_PRESENTED, actor=actor, entity_type="document",
        entity_id=doc.id, audit_session_id=audit_session_id,
        payload={"document": ref, "action_item_id": item.id, "presented_by": actor.actor_id},
    )  # fmt: skip
    return DocumentFile(ref, doc.file_name, content)
