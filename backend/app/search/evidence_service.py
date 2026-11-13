"""Action Item ID만으로 자동 검색 + 근거 참고 답변 (``POST /api/v1/action-items/{id}/auto-search``). 담당: 최윤지. PROPOSED (contracts §5-K).

SIMULATION / NOT FOR REGULATORY USE. 제약회사 내부 직원용 참고 기능입니다. 증빙 선택·적격성·승인 판단이 아닙니다.

클라이언트는 검색어를 보내지 않습니다. 서버가 저장된 ``action_items.request_text``를 검색어로 씁니다.

순서 (앞 단계가 실패하면 뒤 단계를 실행하지 않음 — 거부된 요청의 문장은 외부 모델로 나가지 않음):
1. ``SearchService.check_access`` — ACL(403) → Action Item 없음(404) → 다른 세션(422) → 상태 ASSIGNED·COLLECTING(409).
   ``/api/v1/search``와 같은 순서·같은 오류.
2. 검증 게이트 ``check_searchable`` — request_text 없음, 범위 칸 형식 오류, request_text와 범위 불일치, 복수 Lot 등은
   409 ``INVALID_STATE_TRANSITION`` + ``details.reason = AUTO_SEARCH_BLOCKED`` (검색·기록 없음).
3. ``AnswerService.answer`` (PR #154 코드 그대로) — B0 Top5(`SEARCH_EXECUTED` 기록) → Jev 라우팅 → EA면 근거 답변.
   Jev·답변은 ``EVIDENCE_ANSWER_ENABLED=true``와 키가 있어야 켜집니다(기본 비활성 → DOCUMENT_SEARCH, route_source=disabled).
4. EVIDENCE_ANSWER 경로였다면 ``EVIDENCE_ANSWER_GENERATED`` 기록 (contracts §6.1, PR #155). 질문·발췌·답변 문장은 남기지 않음.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json

from app.action_items.gate import GateResult, check_searchable
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.search.answer_service import AnswerResult, AnswerService
from app.search.service import SearchQuery

from rag_service import answer as _answer
from rag_service import hits as _hits
from rag_service import router as _router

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


def search_config_id(runtime) -> str:
    """실행한 B0 검색 설정의 해시 (contracts §6.1 search_config_id). 모델 태그·청커 버전·검색 방식·깊이·Top K."""
    cache = getattr(runtime, "corpus_cache", None)
    cfg = {"mode": _hits.MODE, "depth": _hits.DEPTH, "top_k": TOP_K,
           "model_tag": getattr(cache, "model_tag", None), "chunker_version": getattr(cache, "chunker_version", None)}
    return "b0:" + hashlib.sha256(json.dumps(cfg, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def answer_event_payload(result: AnswerResult, runtime) -> dict:
    """EVIDENCE_ANSWER_GENERATED payload (contracts §6.1). 질문 원문·발췌·인용 구절·답변 문장은 넣지 않음."""
    a, d = result.answer, result.route
    cited = list(dict.fromkeys((c.document, c.page) for c in a.citations))
    text = a.text if a.status == _answer.ANSWERED else None
    return {
        "action_item_id": result.action_item_id, "route": d.route, "route_source": d.source,
        "router_model": d.model, "router_prompt_version": _router.PROMPT_VERSION if d.source == "jev" else None,
        "answer_status": a.status, "answer_reason": a.reason, "answer_model": a.model,
        "answer_prompt_version": _answer.PROMPT_VERSION, "search_config_id": search_config_id(runtime),
        "evidence_count": len(cited), "citations": [{"document": doc, "page": page} for doc, page in cited],
        "answer_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None,
    }


def record_answer_event(session, actor: ActorContext, item, payload: dict) -> None:
    record_event(session, event_type=EventType.EVIDENCE_ANSWER_GENERATED, actor=actor, entity_type="action_item",
                 entity_id=item.id, audit_session_id=item.audit_session_id, payload=payload)


class EvidenceService:
    def __init__(self, answers: AnswerService, recorder=record_answer_event):
        self.answers, self.recorder = answers, recorder

    def run(self, session, actor: ActorContext, action_item_id, audit_session_id) -> EvidenceResult:
        search = self.answers.search
        item = search.check_access(session, actor, action_item_id, audit_session_id)  # 403/404/422/409
        gate = check_searchable(item)
        if not gate.ok:
            raise AutoSearchBlocked(gate)
        request_text = item.request_text.strip()
        result = self.answers.answer(session, actor, SearchQuery(audit_session_id, item.id, request_text, TOP_K))
        if result.route.route == _router.EVIDENCE_ANSWER:
            self.recorder(session, actor, item, answer_event_payload(result, search.runtime))
        scope = {f: getattr(item, f) for f in ("product_code", "lot_code", "change_number")}
        return EvidenceResult(result, request_text, scope, gate, hit_sections(search.runtime, result.hits))
