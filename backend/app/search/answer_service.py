"""검색 + 질문 라우팅 + 근거 기반 참고 답변 (``POST /api/v1/search/answer``). 담당: 최윤지. PROPOSED (contracts §5-J).

SIMULATION / NOT FOR REGULATORY USE. 제약회사 내부 직원용. 외부 공개·적격성·승인 판단 기능이 아닙니다.

순서 (앞 단계가 실패하면 뒤 단계는 실행하지 않음):
1. 기존 ``SearchService.search_with_context`` — ACL(403)·Action Item(404/422/409)·Scope·B0 Top5·``SEARCH_EXECUTED`` 기록을
   ``/api/v1/search``와 **같은 코드로** 실행. 여기서 실패하면 질문은 외부로 나가지 않습니다(라우터 호출 전).
   병렬 실행을 하지 않는 이유: 권한이 거부될 요청의 질문을 외부 모델에 보내지 않기 위해서입니다.
2. ``JevRouter.route`` — 출력 형태만 분류. 외부로는 질문만 갑니다. 실패·비활성은 DOCUMENT_SEARCH.
3. DOCUMENT_SEARCH → Top5만 (answer_status NOT_REQUESTED).
4. EVIDENCE_ANSWER → Top5 ∩ ACL ∩ 같은 Scope의 전체 본문 → **로컬 simple-1.1** 문서별 요약 생성기.
   검증 통과 문장만 기존 claims/citations로 변환합니다. 문서 발췌는 회사 밖 모델로 보내지 않습니다: ``runs_locally is True``가 아닌 생성기는
   호출하지 않고 UNAVAILABLE(``EXTERNAL_ANSWER_BLOCKED``), 생성기가 없으면 UNAVAILABLE(``LOCAL_ANSWER_NOT_CONFIGURED``).
   답변 단계 오류는 검색 결과를 막지 않습니다(UNAVAILABLE).
5. EVIDENCE_ANSWER 경로면 최종 상태가 정해진 뒤 ``EVIDENCE_ANSWER_GENERATED``를 **요청당 정확히 1건** 기록합니다
   (contracts §6.1). ``SEARCH_EXECUTED``와 같은 요청 트랜잭션입니다. DOCUMENT_SEARCH(disabled·fallback 포함)와
   1단계의 거부·오류는 이 이벤트를 남기지 않습니다. 질문·문서 발췌·인용 구절·답변 문장은 기록하지 않습니다.

- Top5(hits)는 ``/api/v1/search``와 같은 객체·같은 순위입니다. 라우팅·답변은 순위를 바꾸지 않습니다.
- 답변·인용은 참고용이며 증빙 선택·Rule Engine·미리 검사·Release Gate·QA 판단의 입력이 아닙니다.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import os
import threading

from app import search as _ai_path  # noqa: F401  (puts ai/ on the import path)
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.search.service import SearchQuery, SearchService, SearchUnavailable

from rag_service import hits as _hits
from rag_service import router as _router
from rag_service.answer import (ANSWERED, NO_EVIDENCE, NOT_REQUESTED, UNAVAILABLE, GroundedAnswer,
                                LocalAnswerGenerator, answer_generator_from_env)
from rag_service.evidence import extract_evidence
from rag_service.hits import HitInconsistency
from rag_service.router import DOCUMENT_SEARCH, EVIDENCE_ANSWER, JevRouter, RouteDecision

logger = logging.getLogger(__name__)
ENABLED_ENV = "EVIDENCE_ANSWER_ENABLED"


@dataclass(frozen=True)
class AnswerResult:
    action_item_id: object
    route: RouteDecision
    hits: list
    answer: GroundedAnswer


def search_config_id(runtime, top_k: int) -> str:
    """실행한 B0 검색 설정의 고정 식별자 (contracts §6.1 ``search_config_id``): 검색 방식·깊이·Top K·코퍼스 태그 해시."""
    cache = getattr(runtime, "corpus_cache", None)
    cfg = {"mode": _hits.MODE, "depth": _hits.DEPTH, "top_k": top_k,
           "model_tag": getattr(cache, "model_tag", None), "chunker_version": getattr(cache, "chunker_version", None)}
    return "b0:" + hashlib.sha256(json.dumps(cfg, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def answer_event_payload(action_item_id, decision: RouteDecision, answer: GroundedAnswer, generator,
                         generator_called: bool, config_id: str) -> dict:
    """``EVIDENCE_ANSWER_GENERATED`` payload (contracts §6.1). 질문·발췌·인용 구절·답변 문장은 넣지 않습니다.

    citations·evidence_count는 사용자에게 돌려준 ``ANSWERED`` 답이 실제로 인용한 (DocRef, page)만 셉니다.
    거부된 답(``CITATION_OUTSIDE_TOP5`` 등)은 citations=[], evidence_count=0, answer_sha256=null.
    answer_model·answer_prompt_version은 생성기를 실제로 호출했을 때만 채웁니다(추측하지 않음).
    """
    answered = answer.status == ANSWERED
    cited = list(dict.fromkeys((c.document, c.page) for c in answer.citations)) if answered else []
    text = answer.text if answered else None
    return {
        "action_item_id": action_item_id, "route": decision.route, "route_source": decision.source,
        "router_model": decision.model,
        "router_prompt_version": _router.PROMPT_VERSION if decision.source == "jev" else None,
        "answer_status": answer.status, "answer_reason": answer.reason,
        "answer_model": (answer.model or getattr(generator, "model", None)) if generator_called else None,
        "answer_prompt_version": getattr(generator, "prompt_version", None) if generator_called else None,
        "search_config_id": config_id,
        "evidence_count": len(cited), "citations": [{"document": doc, "page": page} for doc, page in cited],
        "answer_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None,
    }


def record_answer_event(session, actor: ActorContext, query: SearchQuery, payload: dict) -> None:
    """Audit Trail 인터페이스(신예림)로 기록. 호출자의 트랜잭션에 들어가며 commit은 요청 단위로 함께 됩니다."""
    record_event(session, event_type=EventType.EVIDENCE_ANSWER_GENERATED, actor=actor, entity_type="action_item",
                 entity_id=query.action_item_id, audit_session_id=query.audit_session_id, payload=payload)


class AnswerService:
    def __init__(self, search: SearchService, router: JevRouter | None, generator: LocalAnswerGenerator | None,
                 enabled: bool = True, evidence=extract_evidence, recorder=record_answer_event):
        self.search, self.router, self.generator, self.enabled = search, router, generator, enabled
        self._evidence, self.recorder = evidence, recorder

    def answer(self, session, actor, query: SearchQuery) -> AnswerResult:
        ctx = self.search.search_with_context(session, actor, query)  # 403/404/409/422/503 그대로 전파 (기록 없음)
        hits = ctx.result.hits
        if not self.enabled or self.router is None:
            decision = RouteDecision(DOCUMENT_SEARCH, "disabled", "FEATURE_DISABLED")
        else:
            decision = self.router.route(query.query_text)
        if decision.route != EVIDENCE_ANSWER:
            return AnswerResult(ctx.result.action_item_id, decision, hits, GroundedAnswer(NOT_REQUESTED))
        answer, called, n_evidence = self._evidence_answer(ctx, query, hits)
        # 공통 기록 지점: 모든 EA 반환 경로가 여기로 모입니다. 위에서 예외가 나면(정해진 결과 없음) 기록하지 않습니다.
        self.recorder(session, actor, query, answer_event_payload(
            ctx.result.action_item_id, decision, answer, self.generator, called,
            search_config_id(self.search.runtime, query.top_k)))
        logger.info("search/answer route=%s source=%s reason=%s confidence=%s answer=%s/%s evidence=%d",
                    decision.route, decision.source, decision.reason, decision.confidence, answer.status,
                    answer.reason, n_evidence)
        return AnswerResult(ctx.result.action_item_id, decision, hits, answer)

    def _evidence_answer(self, ctx, query: SearchQuery, hits) -> tuple[GroundedAnswer, bool, int]:
        """EA 최종 결과, 생성기 호출 여부, 근거 수. 답변 단계의 오류는 결과(UNAVAILABLE)로 바꾸고 예외로 내보내지 않습니다."""
        if not hits or ctx.retriever is None:
            return GroundedAnswer(NO_EVIDENCE, "NO_SEARCH_HITS"), False, 0
        if self.generator is not None and hasattr(self.generator, "generate_documents"):
            if getattr(self.generator, "runs_locally", None) is not True:
                return GroundedAnswer(UNAVAILABLE, "EXTERNAL_ANSWER_BLOCKED"), False, 0
            try:
                answer = self.generator.generate_documents(
                    query.query_text, ctx.retriever.corpus.chunks, self.search.runtime.page_source,
                    hits, ctx.allowed, ctx.scope)
            except Exception:
                logger.warning("simple document summaries failed")
                return GroundedAnswer(UNAVAILABLE, "DOCUMENT_SUMMARIES_FAILED"), True, 0
            hit_refs = {h.document for h in hits}
            if answer.status == ANSWERED and any(c.document not in hit_refs for c in answer.citations):
                answer = GroundedAnswer(NO_EVIDENCE, "CITATION_OUTSIDE_TOP5", model=answer.model)
            return answer, True, len(answer.citations)
        # Compatibility for explicitly injected legacy generators in older clients/tests.
        # Environment construction always selects SimpleAnswerGenerator.
        try:
            evidence = self._evidence(ctx.retriever, query.query_text, ctx.scope, ctx.allowed, hits,
                                      self.search.runtime.page_source)
        except HitInconsistency as exc:
            logger.warning("evidence extraction inconsistent: %s", exc)
            return GroundedAnswer(UNAVAILABLE, "EVIDENCE_INCONSISTENT"), False, 0
        except Exception:  # page source / encoder failure: keep the search result
            logger.exception("evidence extraction failed")
            return GroundedAnswer(UNAVAILABLE, "EVIDENCE_FAILED"), False, 0
        if self.generator is None:
            return GroundedAnswer(UNAVAILABLE, "LOCAL_ANSWER_NOT_CONFIGURED"), False, len(evidence)
        if getattr(self.generator, "runs_locally", None) is not True:  # never hand excerpts to an external model
            return GroundedAnswer(UNAVAILABLE, "EXTERNAL_ANSWER_BLOCKED"), False, len(evidence)
        answer = self.generator.generate(query.query_text, evidence)
        hit_refs = {h.document for h in hits}
        if answer.status == ANSWERED and any(c.document not in hit_refs for c in answer.citations):
            answer = GroundedAnswer(NO_EVIDENCE, "CITATION_OUTSIDE_TOP5", model=answer.model)  # defense in depth
        return answer, True, len(evidence)


_lock = threading.Lock()
_parts: dict = {}


def build_answer_parts(environ=None):
    """운영 경로: Jev + frozen simple-1.1 Qwen. 미설정은 None → UNAVAILABLE."""
    env = os.environ if environ is None else environ
    enabled = (env.get(ENABLED_ENV) or "").strip().lower() == "true"
    return JevRouter.from_env(env), answer_generator_from_env(env), enabled


def get_answer_parts():
    with _lock:
        if not _parts:
            _parts["value"] = build_answer_parts()
        return _parts["value"]


def reset_answer_parts() -> None:
    """Tests only."""
    with _lock:
        _parts.clear()


__all__ = ["AnswerService", "AnswerResult", "SearchUnavailable", "answer_event_payload", "build_answer_parts",
           "get_answer_parts", "record_answer_event", "search_config_id"]
