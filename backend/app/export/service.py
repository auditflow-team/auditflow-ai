"""ZIP Export — DB·Release Gate 연결 (담당: 유수환). contracts §5-C, §7.

순서 (앞에서 막히면 뒤는 하지 않음)
1. QA_HEAD만                                  → ActorRejected ROLE_NOT_ALLOWED (403)
2. 감사 세션이 있는지                          → NotFound (404)
3. 파일 저장 위치(DOCUMENT_STORAGE_PATH)       → FileStoreUnavailable (503) — 해시 확인 없이 내보내지 않음
4. 후보 = 이 세션의 ACTIVE 공개 승인 DocRef 전체
5. Release Gate 재판정 (요청마다, 파일 해시 포함). 판정·제외 사유는 Gate가 RELEASE_GATE_EVALUATED로 기록
6. 허용 0건                                    → EXPORT_BLOCKED 기록 후 NothingToExport (409 NOTHING_TO_EXPORT)
7. 허용 문서마다 read_verified_bytes로 읽음 — Gate 확인 뒤 파일이 바뀌었으면 ZIP 전체를 멈춤
   (EXPORT_BLOCKED, HashMismatch/NotFound). Gate가 허용한 문서를 조용히 빼지 않음
8. Action Item 연결: evidence_selections에서 SUBMITTED이고 DocRef 세 값이 모두 같고, 그 Action Item이 AUDIT_READY인 행만.
   아직 보완·검토 중인 건의 폴더에 넣으면 ZIP만 보고 그 건의 답처럼 보이므로 기타/로 보냄 (§7-10, 2026-11-11)
9. ZIP 생성 → EXPORT_COMPLETED(포함 DocRef·배치) 기록

감사 종료 여부는 보지 않습니다 — 종료 뒤에도 ZIP Export는 됩니다 (§3.5). 공개 판단은 Release Gate에만 있습니다.
EXPORT_BLOCKED는 세션에 추가된 상태로 예외를 냅니다. 호출자가 commit해야 남습니다.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus, EvidenceSelectionStatus, ReleaseApprovalStatus, Role
from app.db.models import ActionItem, AuditSession, Document, EvidenceSelection, ReleaseApproval
from app.export.zip_builder import ExportDocument, ExportMeta, ItemFolder, build_zip, zip_file_name
from app.governance.actor_check import require_role
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.file_access import read_verified_bytes, require_files_dir
from app.governance.release_gate import DocRef, HashMismatch, NotFound, evaluate_release_gate

NOTHING_TO_EXPORT = "NOTHING_TO_EXPORT"


class NothingToExport(Exception):
    """Release Gate를 통과한 문서가 없음 (409, contracts §7-9). EXPORT_BLOCKED가 세션에 추가된 상태."""


@dataclass(frozen=True)
class ExportResult:
    file_name: str
    content: bytes
    document_count: int
    file_count: int


def _blocked(session: Session, actor: ActorContext, audit_session_id: uuid.UUID, reason: str, **extra) -> None:
    record_event(
        session, event_type=EventType.EXPORT_BLOCKED, actor=actor, entity_type="audit_session",
        entity_id=audit_session_id, audit_session_id=audit_session_id, payload={"reason": reason, **extra},
    )  # fmt: skip


def approved_candidates(session: Session, audit_session_id: uuid.UUID) -> list[DocRef]:
    """이 세션의 ACTIVE 공개 승인 DocRef (중복 제거, 순서 고정). 판정은 Gate가 다시 합니다."""
    rows = session.execute(
        select(ReleaseApproval.document_id, ReleaseApproval.document_version, ReleaseApproval.document_sha256)
        .where(ReleaseApproval.audit_session_id == audit_session_id,
               ReleaseApproval.status == ReleaseApprovalStatus.ACTIVE.value)
        .distinct()
        .order_by(ReleaseApproval.document_id, ReleaseApproval.document_version, ReleaseApproval.document_sha256)
    )  # fmt: skip
    return [DocRef(d, v, h) for d, v, h in rows]


def submitted_items(session: Session, audit_session_id: uuid.UUID, refs: list[DocRef]) -> dict[DocRef, list[ItemFolder]]:
    """DocRef → 그 DocRef 그대로 제출(SUBMITTED)된 이 세션의 AUDIT_READY Action Item.

    제외·다른 버전 행, 그리고 아직 AUDIT_READY가 아닌 건(보완·검토 중)은 연결로 보지 않음 → 기타/ (§7-10).
    """
    if not refs:
        return {}
    rows = session.execute(
        select(EvidenceSelection.document_id, EvidenceSelection.document_version, EvidenceSelection.document_sha256,
               ActionItem.id, ActionItem.display_no, ActionItem.title)
        .join(ActionItem, ActionItem.id == EvidenceSelection.action_item_id)
        .where(ActionItem.audit_session_id == audit_session_id,
               EvidenceSelection.status == EvidenceSelectionStatus.SUBMITTED.value,
               ActionItem.status == ActionItemStatus.AUDIT_READY.value,
               EvidenceSelection.document_id.in_(sorted({r.document_id for r in refs})))
        .order_by(ActionItem.display_no.nulls_last(), ActionItem.id)
    )  # fmt: skip
    wanted = set(refs)
    out: dict[DocRef, list[ItemFolder]] = {}
    for doc_id, version, sha, item_id, display_no, title in rows:
        ref = DocRef(doc_id, version, sha)
        if ref not in wanted:
            continue
        folders = out.setdefault(ref, [])
        if all(f.action_item_id != str(item_id) for f in folders):
            folders.append(ItemFolder(str(item_id), display_no, title))
    return out


def export_zip(
    session: Session,
    *,
    audit_session_id: uuid.UUID,
    actor: ActorContext,
    files_dir: Path | None,
    now: datetime | None = None,
) -> ExportResult:
    require_role(actor, Role.QA_HEAD)
    audit_session = session.get(AuditSession, audit_session_id)
    if audit_session is None:
        raise NotFound(f"감사 세션이 없습니다: {audit_session_id}")
    files_dir = require_files_dir(files_dir)

    candidates = approved_candidates(session, audit_session_id)
    gate = evaluate_release_gate(session, audit_session_id=audit_session_id, candidates=candidates, actor=actor,
                                 files_dir=files_dir)  # fmt: skip
    if not gate.allowed:
        _blocked(session, actor, audit_session_id, NOTHING_TO_EXPORT,
                 candidate_count=len(candidates), excluded_count=len(gate.excluded))  # fmt: skip
        raise NothingToExport("공개 가능한 문서가 없습니다 (Release Gate를 통과한 문서 0건)")

    links = submitted_items(session, audit_session_id, list(gate.allowed))
    docs: list[ExportDocument] = []
    for ref in gate.allowed:
        doc = session.get(Document, ref.document_id)
        try:
            content = read_verified_bytes(files_dir, doc)  # Gate 확인 뒤 바뀐 파일이면 여기서 막힘
        except (HashMismatch, NotFound) as exc:
            _blocked(session, actor, audit_session_id, "FILE_CHANGED_AFTER_GATE", document=ref)
            raise HashMismatch(f"ZIP을 만드는 중 문서 파일이 바뀌었습니다 ({doc.doc_key}). 다시 시도해 주세요") from exc
        docs.append(ExportDocument(
            document_id=str(ref.document_id), version=ref.version, sha256=ref.sha256, doc_key=doc.doc_key,
            document_number=doc.document_number, title=doc.title, file_name=doc.file_name, content=content,
            items=tuple(links.get(ref, ())),
        ))  # fmt: skip

    generated_at = now or datetime.now(UTC)
    meta = ExportMeta(audit_session.code, audit_session.title, generated_at, actor.actor_id, actor.role, gate.evaluated_at)
    content, placements = build_zip(meta, docs)
    file_name = zip_file_name(audit_session.code, generated_at)
    record_event(
        session, event_type=EventType.EXPORT_COMPLETED, actor=actor, entity_type="audit_session",
        entity_id=audit_session_id, audit_session_id=audit_session_id,
        payload={
            "file_name": file_name,
            "zip_sha256": hashlib.sha256(content).hexdigest(),
            "included": list(gate.allowed),
            "placements": [{"path": p.path, "document_id": p.document.document_id,
                            "action_item_id": p.item.action_item_id if p.item else None} for p in placements],
            "gate_evaluated_at": gate.evaluated_at,
        },
    )  # fmt: skip
    return ExportResult(file_name, content, len(docs), len(placements))
