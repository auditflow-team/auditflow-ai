"""증빙 미리 검사 (담당: 신예림). 검색 Top 5 카드의 규칙 결과 배지용 — PROPOSED (2026-11-06 최윤지·유수환·신예림 방향 합의).

**최종 판정이 아닙니다.** 아무것도 바꾸지 않습니다 (Action Item 상태·증빙 선택·Error Ticket·공개 승인 모두 그대로).
최종 판정은 지금처럼 '제출하고 검증'(evidence.submit_evidence)에서만 하고, 그때 기록합니다. 결과에는 항상 final=False.
실행했다는 사실만 EVIDENCE_PRECHECKED 1건으로 남깁니다 (호출 1번에 1건, 2026-11-09 최윤지 동의).
  payload: action_item_id, documents[{document, verdict, error_codes}], rule_set_version, context_check_status, final=false.
  본문 일부가 들어가는 finding 메시지는 기록하지 않습니다. 이 기록은 다음 단계를 여는 근거가 아닙니다.

검사 범위: 문서 하나씩 보는 규칙만 (승인·범위·버전·해시·공개 제한·효력일 + 본문 누락 검사).
    필수 증빙이 다 모였는지(REQ)는 묶음 전체를 봐야 해서 하지 않습니다.
검색 점수는 입력으로 받지 않습니다 (contracts §0-6).

판정 순서 (앞에서 막히면 뒤는 보지 않음)
1. 요청 문서 1~10건, 중복 없음                                  → PrecheckInvalid (422)
2. ADMIN이 아니고 검색 권한이 있는 사용자 (아무것도 조회하기 전) → ActorRejected / PrecheckDenied (403)
   권한 없는 사용자가 404·403 차이로 Action Item 존재 여부를 알지 못하게 (최윤지 지적)
3. Action Item이 있고 ASSIGNED·COLLECTING (검색 API와 같은 조건) → NotFound (404) / InvalidTransition (409)
4. 모든 문서가 그 사용자의 검색 허용 범위 안                     → PrecheckDenied (403)
   **버전·해시 판정보다 먼저** 봅니다. 없는 문서와 범위 밖 문서를 구분하지 않아(둘 다 403) 존재 여부도 드러나지 않습니다 (최윤지 요청).
5. 문서별 규칙 + 본문 검사 → verdict BLOCKING / WARNING / CLEAR
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.db.enums import ActionItemStatus, Severity
from app.db.models import ActionItem
from app.governance.acl import AclDenied, ensure_search_grant, search_allowed_document_ids
from app.governance.actor_check import ensure_document_access
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.context_checker import CONTEXT_RULE_SET_VERSION, PageSource, run_context_checks
from app.governance.evidence import _registry_for, scope_for
from app.governance.rule_engine import RULE_SET_VERSION, DocRef, Finding, run_document_rules
from app.governance.state_machine import InvalidTransition, NotFound

MAX_DOCUMENTS = 10
PRECHECKABLE = frozenset({ActionItemStatus.ASSIGNED.value, ActionItemStatus.COLLECTING.value})


class PrecheckInvalid(ValueError):
    """요청 형식 오류 (422)."""


class PrecheckDenied(Exception):
    """검색 허용 범위 밖 문서가 있음 (403). 어느 문서인지·존재하는지는 알려주지 않습니다."""


@dataclass(frozen=True)
class DocumentPrecheck:
    document: DocRef
    verdict: str  # BLOCKING | WARNING | CLEAR
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class PrecheckResult:
    action_item_id: uuid.UUID
    final: bool  # 항상 False: 최종 판정이 아님
    rule_set_version: str
    # 판정 기준일(보통 감사일). 배지가 "검색 질문 기준"과 "감사일 기준 판정"을 구분해 보여 주도록 응답에 둠 (2026-11-11 합의)
    reference_date: date
    context_rule_set_version: str  # 본문 검사(Context Checker) 규칙 세트 버전
    context_check_status: str  # RUN | NOT_CONNECTED
    checked_at: datetime
    results: tuple[DocumentPrecheck, ...]


def _verdict(findings: list[Finding]) -> str:
    if any(f.severity == Severity.BLOCKING for f in findings):
        return "BLOCKING"
    return "WARNING" if findings else "CLEAR"


def precheck_documents(
    session: Session,
    *,
    actor: ActorContext,
    action_item_id: uuid.UUID,
    refs: list[DocRef],
    page_source: PageSource | None,
    now: datetime | None = None,
) -> PrecheckResult:
    if not 1 <= len(refs) <= MAX_DOCUMENTS:
        raise PrecheckInvalid(f"미리 검사할 문서는 1~{MAX_DOCUMENTS}건이어야 합니다")
    if len(set(refs)) != len(refs):
        raise PrecheckInvalid("같은 문서(DocRef)가 중복됐습니다")
    ensure_document_access(actor)
    try:
        ensure_search_grant(actor)
    except AclDenied as exc:
        raise PrecheckDenied("검색 권한이 없는 사용자입니다") from exc
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    if item.status not in PRECHECKABLE:
        raise InvalidTransition(f"Action Item이 {item.status} 상태라 미리 검사할 수 없습니다 (ASSIGNED·COLLECTING만)")
    allowed = search_allowed_document_ids(session, actor, item)
    if any(ref.document_id not in allowed for ref in refs):
        raise PrecheckDenied("검색 허용 범위 밖의 문서가 포함돼 있습니다")

    scope = scope_for(session, item)  # REQ(묶음 판정)는 check_required_evidence를 부르지 않아서 제외됨
    registry = _registry_for(session, {r.document_id for r in refs})
    context = run_context_checks(refs, page_source)
    results = []
    for ref in refs:
        findings = run_document_rules(ref, registry[ref.document_id], scope, registry)
        findings += [f for f in context.findings if f.document == ref]
        findings.sort(key=lambda f: f.rule_id)
        results.append(DocumentPrecheck(ref, _verdict(findings), tuple(findings)))
    result = PrecheckResult(
        action_item_id=item.id,
        final=False,
        rule_set_version=RULE_SET_VERSION,
        reference_date=scope.reference_date,
        context_rule_set_version=CONTEXT_RULE_SET_VERSION,
        context_check_status=context.status,
        checked_at=now or datetime.now(UTC),
        results=tuple(results),
    )
    record_event(
        session, event_type=EventType.EVIDENCE_PRECHECKED, actor=actor, entity_type="action_item", entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={
            "action_item_id": item.id, "final": False, "rule_set_version": RULE_SET_VERSION,
            "reference_date": scope.reference_date, "context_rule_set_version": CONTEXT_RULE_SET_VERSION,
            "context_check_status": context.status,
            # 판정 코드만. 본문 일부가 들어가는 finding 메시지는 남기지 않음
            "documents": [{"document": r.document, "verdict": r.verdict,
                           "error_codes": sorted({f.error_code for f in r.findings})} for r in results],
        },
    )  # fmt: skip
    return result
