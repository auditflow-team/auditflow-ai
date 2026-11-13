"""Action Item ID만으로 자동 검색 + 근거 참고 답변 (``POST /api/v1/action-items/{id}/auto-search``). 담당: 최윤지. PROPOSED (contracts §5-K).

SIMULATION / NOT FOR REGULATORY USE. 제약회사 내부 직원용 참고 기능입니다. 증빙 선택·적격성·승인 판단이 아닙니다.

클라이언트는 검색어를 보내지 않습니다. 서버가 저장된 ``action_items.request_text``를 검색어로 씁니다.

순서 (앞 단계가 실패하면 뒤 단계를 실행하지 않음 — 거부된 요청의 문장은 외부 모델로 나가지 않음):
1. ``SearchService.check_access`` — ACL(403) → Action Item 없음(404) → 다른 세션(422) → 상태 ASSIGNED·COLLECTING(409).
   ``/api/v1/search``와 같은 순서·같은 오류.
2. 검증 게이트 ``check_searchable`` — request_text 없음, 범위 칸 형식 오류, request_text와 범위 불일치, 복수 Lot 등은
   409 ``INVALID_STATE_TRANSITION`` + ``details.reason = AUTO_SEARCH_BLOCKED`` (검색·기록 없음).
3. ``AnswerService.answer`` (main, PR #154 그대로) — B0 Top5(`SEARCH_EXECUTED` 기록) → Jev 라우팅 → EA면 로컬 근거 답변.
   Jev·답변은 ``EVIDENCE_ANSWER_ENABLED=true``와 설정이 있어야 켜집니다(기본 비활성 → DOCUMENT_SEARCH, route_source=disabled).
   ``EVIDENCE_ANSWER_GENERATED``(contracts §6.1)도 ``AnswerService``가 EA 경로에서 요청당 1건 남깁니다. 이 모듈은 기록하지 않습니다
   (중복 방지). 문서 발췌는 외부로 나가지 않습니다(로컬 생성기 전용, contracts §0-3).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.action_items.gate import GateResult, check_searchable
from app.governance.audit_trail import ActorContext
from app.search.answer_service import AnswerResult, AnswerService
from app.search.service import SearchQuery


TOP_K = 5


class AutoSearchBlocked(Exception):
    """검증 게이트가 자동 검색을 막음 (409 AUTO_SEARCH_BLOCKED)."""

    def __init__(self, gate: GateResult):
        super().__init__("; ".join(f.message for f in gate.blocking))
        self.gate = gate


@dataclass(frozen=True)
class EvidenceResult:
    answer: AnswerResult
    request_text: str
    scope: dict
    gate: GateResult
    # (DocRef, page) → 그 페이지 청크의 원문 소제목. 한 페이지에 소제목이 여러 개면 None (추측하지 않음)
    hit_sections: dict


def hit_sections(runtime, hits) -> dict:
    """검색 Top5 각 (문서, 페이지)의 section_path. ``SearchHit`` 계약(§5-A, 필드 고정 테스트)을 바꾸지 않으려고
    검색이 쓴 같은 코퍼스에서 찾습니다. 같은 페이지에 서로 다른 소제목이 있으면 None."""
    if not hits:
        return {}
    retriever, _ = runtime.corpus_cache.get()
    out = {}
    for h in hits:
        paths = {c.section_path for c in retriever.corpus.chunks
                 if c.document.ref == h.document and c.page_start <= h.page <= c.page_end and c.section_path}
        out[(h.document, h.page)] = paths.pop() if len(paths) == 1 else None
    return out


class EvidenceService:
    def __init__(self, answers: AnswerService):
        self.answers = answers

    def run(self, session, actor: ActorContext, action_item_id, audit_session_id) -> EvidenceResult:
        search = self.answers.search
        item = search.check_access(session, actor, action_item_id, audit_session_id)  # 403/404/422/409
        gate = check_searchable(item)
        if not gate.ok:
            raise AutoSearchBlocked(gate)
        request_text = item.request_text.strip()
        # SEARCH_EXECUTED·EVIDENCE_ANSWER_GENERATED는 AnswerService가 같은 트랜잭션에 기록 (여기서 다시 기록하지 않음)
        result = self.answers.answer(session, actor, SearchQuery(audit_session_id, item.id, request_text, TOP_K))
        scope = {f: getattr(item, f) for f in ("product_code", "lot_code", "change_number")}
        return EvidenceResult(result, request_text, scope, gate, hit_sections(search.runtime, result.hits))
