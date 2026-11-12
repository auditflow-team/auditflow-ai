"""Release Gate와 QA 공개 승인 (contracts §3.2, §5-C, §7, 담당: 신예림).

외부로 나가는 모든 경로(ZIP Export 등)는 evaluate_release_gate()를 거칩니다.
ZIP Export는 다운로드 요청마다 이 함수를 다시 호출하고, 결과의 allowed만 넣습니다.
이전 판정 결과를 저장해 두었다가 재사용하지 않습니다 (contracts §5-C, CONFIRMED).

판정 순서 (문서마다, 처음 걸린 사유 하나로 제외):
    1. 문서가 등록돼 있는가              아니면 NOT_APPROVED
    2. ACL                               아니면 ACL_DENIED
    3. 요청 버전 = 등록 버전              아니면 VERSION_MISMATCH
    4. 요청 해시 = 등록 해시              아니면 HASH_MISMATCH
    5. (files_dir를 주면) 실제 파일 해시 = 등록 해시   아니면 HASH_MISMATCH
    6. 이 세션에 같은 DocRef의 ACTIVE 승인이 있는가   (require_approval=False면 건너뜀 — 아래)
         있으면 allowed
         같은 DocRef 승인이 모두 REVOKED  APPROVAL_REVOKED
         그 밖                            NOT_APPROVED

QA 공개 승인(6번)이 필요한 경로 (2026-11-12 팀 결정, ADR-015)
- ZIP Export(파일째 감사 후 반출): 필요 (기본값 require_approval=True)
- Front Room 문서 제시(담당자가 감사관에게 화면으로 보여 줌): 불필요 — presentation.py가 require_approval=False로 부릅니다.
  제시는 대신 Action Item이 감사 대기(AUDIT_READY, 책임자 검토 통과)이고 그 건의 제출 증빙이어야 합니다.
  1~5번(등록·공개 등급·버전·해시·파일 해시)은 두 경로 모두 그대로 봅니다.

ACL을 승인 여부보다 먼저 보는 이유: 권한이 없는 사람에게 승인 상태도 알려 주지 않기 위해서입니다.

검색 점수, Rule Engine 통과 여부, Action Item의 AUDIT_READY는 판정에 쓰지 않습니다.
(contracts §0-6, §4.4: AUDIT_READY ≠ APPROVED_FOR_RELEASE)
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import DisclosureClass, ErrorTicketStatus, ReleaseApprovalStatus, Role, Severity
from app.db.models import ActionItem, AuditSession, Document, ErrorTicket, ReleaseApproval
from app.governance.actor_check import require_role
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.session_guard import ensure_session_open


class ReasonCode(StrEnum):
    """contracts §5-C 제외 사유 — PROPOSED."""

    NOT_APPROVED = "NOT_APPROVED"
    APPROVAL_REVOKED = "APPROVAL_REVOKED"
    HASH_MISMATCH = "HASH_MISMATCH"
    VERSION_MISMATCH = "VERSION_MISMATCH"
    ACL_DENIED = "ACL_DENIED"


@dataclass(frozen=True)
class DocRef:
    """contracts §1 DocRef. (Rule Engine PR의 DocRef와 같은 모양. 둘 다 병합되면 하나로 합칠 예정)"""

    document_id: uuid.UUID
    version: str
    sha256: str


@dataclass(frozen=True)
class ExcludedDoc:
    document: DocRef
    reason_code: ReasonCode


@dataclass(frozen=True)
class GateResult:
    """contracts §5-C 출력."""

    audit_session_id: uuid.UUID
    allowed: tuple[DocRef, ...]
    excluded: tuple[ExcludedDoc, ...]
    evaluated_at: datetime


class ReleaseError(ValueError):
    """호출 자체가 잘못된 경우 (판정 결과로 제외하는 것과는 다름)."""


class NotFound(ReleaseError):
    pass


class HashMismatch(ReleaseError):
    """공개 승인 요청의 해시가 등록 해시와 다름 → API에서 409 HASH_MISMATCH (contracts §3.2)."""

    code = "HASH_MISMATCH"


class VersionMismatch(ReleaseError):
    code = "VERSION_MISMATCH"


class InvalidStateTransition(ReleaseError):
    code = "INVALID_STATE_TRANSITION"


class OpenBlockingTickets(InvalidStateTransition):
    """[조건 A, 2026-11-11 세 명 합의] 이 세션에서 이 문서에 열린 BLOCKING Error Ticket이 있어 공개 승인할 수 없음 → 409."""

    reason = "OPEN_BLOCKING_TICKETS"

    def __init__(self, ticket_ids: list[uuid.UUID]):
        super().__init__(f"이 문서에 아직 닫히지 않은 BLOCKING Error Ticket이 {len(ticket_ids)}건 있습니다")
        self.ticket_ids = ticket_ids


# 닫힌 상태: 해결(RESOLVED)·반려(REJECTED). 그 밖(OPEN·ASSIGNED·FIX_IN_PROGRESS·RECHECK)은 열린 티켓 (contracts §4.3)
_CLOSED_TICKET_STATUSES = (ErrorTicketStatus.RESOLVED.value, ErrorTicketStatus.REJECTED.value)


def open_blocking_ticket_ids(session: Session, audit_session_id: uuid.UUID, document_id: uuid.UUID) -> list[uuid.UUID]:
    """이 세션 Action Item에 걸린, 이 문서의 열린 BLOCKING 티켓 id (순서 고정).

    티켓에는 문서 ID만 있고 버전·해시가 없습니다(contracts §4.3 `document`는 PROPOSED). 그래서 버전과 상관없이
    같은 문서의 열린 티켓이면 막습니다 — 안전 쪽. 문서를 지정하지 않은 티켓(document_id NULL)은 보지 않습니다.
    """
    return list(
        session.scalars(
            select(ErrorTicket.id)
            .join(ActionItem, ActionItem.id == ErrorTicket.action_item_id)
            .where(
                ActionItem.audit_session_id == audit_session_id,
                ErrorTicket.document_id == document_id,
                ErrorTicket.severity == Severity.BLOCKING.value,
                ErrorTicket.status.not_in(_CLOSED_TICKET_STATUSES),
            )
            .order_by(ErrorTicket.id)
        )
    )


# ---------- ACL ----------

AclCheck = Callable[[ActorContext, Document], bool]


def disclosure_class_acl(actor: ActorContext, document: Document) -> bool:
    """임시 ACL: 문서의 공개 구분만 봅니다.

    역할(role) 값 목록이 TBD라서 역할별 규칙은 아직 넣지 않았습니다.
    역할 값이 정해지면 ACL 모듈(WBS 예정)로 바꾸고, 이 함수는 그 일부가 됩니다.
    '내부·감사 공개 가능' 문서만 외부 공개 대상이 될 수 있습니다.
    """
    return document.disclosure_class == DisclosureClass.AUDIT_DISCLOSABLE.value


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_matches(document: Document, files_dir: Path) -> bool:
    if not document.file_name:
        return False
    path = files_dir / document.file_name
    return path.is_file() and _sha256_of(path) == document.sha256


def _unique(candidates: Iterable[DocRef]) -> list[DocRef]:
    seen: set[DocRef] = set()
    out = []
    for ref in candidates:
        if ref not in seen:
            seen.add(ref)
            out.append(ref)
    return out


def _judge(
    ref: DocRef,
    document: Document | None,
    approvals: list[ReleaseApproval],
    actor: ActorContext,
    acl: AclCheck,
    files_dir: Path | None,
    require_approval: bool = True,
) -> ReasonCode | None:
    """None이면 허용, 아니면 제외 사유."""
    if document is None:
        return ReasonCode.NOT_APPROVED
    if not acl(actor, document):
        return ReasonCode.ACL_DENIED
    if ref.version != document.version:
        return ReasonCode.VERSION_MISMATCH
    if document.sha256 is None or ref.sha256 != document.sha256:
        return ReasonCode.HASH_MISMATCH
    if files_dir is not None and not _file_matches(document, files_dir):
        return ReasonCode.HASH_MISMATCH
    if not require_approval:  # Front Room 문서 제시 (ADR-015)
        return None

    same_ref = [
        a
        for a in approvals
        if a.document_version == ref.version and a.document_sha256 == ref.sha256
    ]
    if any(a.status == ReleaseApprovalStatus.ACTIVE.value for a in same_ref):
        return None
    if same_ref:  # 같은 DocRef 승인이 있었지만 모두 무효화됨
        return ReasonCode.APPROVAL_REVOKED
    return ReasonCode.NOT_APPROVED


def evaluate_release_gate(
    session: Session,
    *,
    audit_session_id: uuid.UUID,
    candidates: Iterable[DocRef],
    actor: ActorContext,
    acl: AclCheck = disclosure_class_acl,
    files_dir: Path | None = None,
    now: datetime | None = None,
    require_approval: bool = True,
) -> GateResult:
    """후보 문서마다 공개 가능 여부를 판정하고 RELEASE_GATE_EVALUATED를 기록합니다.

    - 문서·승인 정보는 호출자가 보낸 값이 아니라 DB에 저장된 값으로 판단합니다.
    - files_dir를 주면 실제 파일 바이트의 해시도 확인합니다 (contracts §7-5, 위치 PROPOSED).
    - commit은 호출자가 합니다. 기록이 실패하면 판정도 완료되지 않습니다.
    - require_approval=False는 Front Room 문서 제시 전용입니다 (QA 공개 승인 확인을 건너뜀, ADR-015).
      기록 payload의 approval_checked로 어느 판정이었는지 남깁니다.
    """
    if session.get(AuditSession, audit_session_id) is None:
        raise NotFound(f"감사 세션이 없습니다: {audit_session_id}")
    refs = _unique(candidates)
    doc_ids = {r.document_id for r in refs}

    documents = {
        d.id: d for d in session.scalars(select(Document).where(Document.id.in_(doc_ids)))
    }
    approvals: dict[uuid.UUID, list[ReleaseApproval]] = {}
    for a in session.scalars(
        select(ReleaseApproval).where(
            ReleaseApproval.audit_session_id == audit_session_id,
            ReleaseApproval.document_id.in_(doc_ids),
        )
    ):
        approvals.setdefault(a.document_id, []).append(a)

    allowed: list[DocRef] = []
    excluded: list[ExcludedDoc] = []
    for ref in refs:
        reason = _judge(
            ref,
            documents.get(ref.document_id),
            approvals.get(ref.document_id, []),
            actor,
            acl,
            files_dir,
            require_approval,
        )
        if reason is None:
            allowed.append(ref)
        else:
            excluded.append(ExcludedDoc(ref, reason))

    result = GateResult(
        audit_session_id=audit_session_id,
        allowed=tuple(allowed),
        excluded=tuple(excluded),
        evaluated_at=now or datetime.now(UTC),
    )
    record_event(
        session,
        event_type=EventType.RELEASE_GATE_EVALUATED,
        actor=actor,
        entity_type="audit_session",
        entity_id=audit_session_id,
        audit_session_id=audit_session_id,
        payload={
            "allowed": result.allowed,
            "excluded": result.excluded,
            "file_hash_checked": files_dir is not None,
            "approval_checked": require_approval,
            "evaluated_at": result.evaluated_at,
        },
    )
    return result


# ---------- QA 공개 승인 · 무효화 (contracts §3.2) ----------


def approve_release(
    session: Session,
    *,
    audit_session_id: uuid.UUID,
    document: DocRef,
    actor: ActorContext,
    comment: str | None = None,
) -> ReleaseApproval:
    """DocRef 하나를 이 세션에서 외부 공개 승인합니다. RELEASE_APPROVED를 기록합니다.

    QA 역할만 할 수 있습니다 (contracts §5-G, ADR-011). 아니면 ActorRejected(ROLE_NOT_ALLOWED) → 403.
    """
    require_role(actor, Role.QA)
    if session.get(AuditSession, audit_session_id) is None:
        raise NotFound(f"감사 세션이 없습니다: {audit_session_id}")
    ensure_session_open(session, audit_session_id)  # 종료 후 공개 승인 금지. 무효화는 허용 (contracts §3.5)
    registered = session.get(Document, document.document_id)
    if registered is None:
        raise NotFound(f"등록되지 않은 문서입니다: {document.document_id}")
    if document.version != registered.version:
        raise VersionMismatch(
            f"등록 버전({registered.version})과 요청 버전({document.version})이 다릅니다"
        )
    if registered.sha256 is None or document.sha256 != registered.sha256:
        raise HashMismatch("요청한 해시가 등록된 파일 해시와 다릅니다")
    # [조건 A, 2026-11-11 세 명 합의] 열린 BLOCKING 티켓이 있는 문서는 공개 승인하지 않음. 이미 한 승인은 건드리지 않음
    if ticket_ids := open_blocking_ticket_ids(session, audit_session_id, document.document_id):
        raise OpenBlockingTickets(ticket_ids)

    already = session.scalar(
        select(ReleaseApproval).where(
            ReleaseApproval.audit_session_id == audit_session_id,
            ReleaseApproval.document_id == document.document_id,
            ReleaseApproval.document_version == document.version,
            ReleaseApproval.document_sha256 == document.sha256,
            ReleaseApproval.status == ReleaseApprovalStatus.ACTIVE.value,
        )
    )
    if already is not None:
        raise InvalidStateTransition("이미 공개 승인된 문서 버전입니다")

    approval = ReleaseApproval(
        audit_session_id=audit_session_id,
        document_id=document.document_id,
        document_version=document.version,
        document_sha256=document.sha256,
        status=ReleaseApprovalStatus.ACTIVE.value,
        comment=comment,
        approved_by=actor.actor_id,
    )
    session.add(approval)
    session.flush()
    record_event(
        session,
        event_type=EventType.RELEASE_APPROVED,
        actor=actor,
        entity_type="release_approval",
        entity_id=approval.id,
        audit_session_id=audit_session_id,
        payload={"document": document, "comment": comment},
    )
    return approval


def revoke_release_approval(
    session: Session,
    approval_id: uuid.UUID,
    *,
    actor: ActorContext,
    reason: str,
) -> ReleaseApproval:
    """공개 승인을 무효화합니다. 행은 지우지 않고 REVOKED로 바꿉니다 (삭제는 DB 트리거가 막음).

    무효화 이후의 모든 Gate 판정에서 이 DocRef는 빠집니다 (contracts §7-6). QA 역할만 (contracts §5-G).
    """
    require_role(actor, Role.QA)
    if not reason or not reason.strip():
        raise ReleaseError("무효화 사유가 필요합니다")
    approval = session.get(ReleaseApproval, approval_id, with_for_update=True)
    if approval is None:
        raise NotFound(f"공개 승인이 없습니다: {approval_id}")
    if approval.status != ReleaseApprovalStatus.ACTIVE.value:
        raise InvalidStateTransition("이미 무효화된 승인입니다")

    approval.status = ReleaseApprovalStatus.REVOKED.value
    approval.revoked_by = actor.actor_id
    approval.revoked_at = datetime.now(UTC)
    approval.revoke_reason = reason
    session.flush()
    record_event(
        session,
        event_type=EventType.RELEASE_APPROVAL_REVOKED,
        actor=actor,
        entity_type="release_approval",
        entity_id=approval.id,
        audit_session_id=approval.audit_session_id,
        payload={
            "document": DocRef(
                approval.document_id, approval.document_version, approval.document_sha256
            ),
            "reason": reason,
        },
    )
    return approval
