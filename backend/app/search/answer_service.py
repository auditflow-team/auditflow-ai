"""검색 + 질문 라우팅 + 근거 기반 참고 답변 (``POST /api/v1/search/answer``). 담당: 최윤지. PROPOSED (contracts §5-J).

SIMULATION / NOT FOR REGULATORY USE. 제약회사 내부 직원용. 외부 공개·적격성·승인 판단 기능이 아닙니다.

순서 (앞 단계가 실패하면 뒤 단계는 실행하지 않음):
1. 기존 ``SearchService.search_with_context`` — ACL(403)·Action Item(404/422/409)·Scope·B0 Top5·``SEARCH_EXECUTED`` 기록을
   ``/api/v1/search``와 **같은 코드로** 실행. 여기서 실패하면 질문은 외부로 나가지 않습니다(라우터 호출 전).
   병렬 실행을 하지 않는 이유: 권한이 거부될 요청의 질문을 외부 모델에 보내지 않기 위해서입니다.
2. ``JevRouter.route`` — 출력 형태만 분류. 실패·비활성은 DOCUMENT_SEARCH.
3. DOCUMENT_SEARCH → Top5만 (answer_status NOT_REQUESTED).
4. EVIDENCE_ANSWER → ``extract_evidence``(Top5 ∩ ACL 허용 ∩ 같은 Scope 안의 원문 청크) → ``AnswerGenerator``(검증 실패 시
   NO_EVIDENCE). 답변 단계 오류는 검색 결과를 막지 않습니다(UNAVAILABLE).

- Top5(hits)는 ``/api/v1/search``와 같은 객체·같은 순위입니다. 라우팅·답변은 순위를 바꾸지 않습니다.
- 답변·인용은 참고용이며 증빙 선택·Rule Engine·미리 검사·Release Gate·QA 판단의 입력이 아닙니다.
- Audit Trail: 검색은 기존 ``SEARCH_EXECUTED``로 기록됩니다. 답변 생성 기록 이벤트는 신예림 담당 영역이라 아직 없습니다
  (변경 제안: contracts §5-J). 그 전까지는 서버 로그(경로·상태·모델·지연, 원문 없음)만 남깁니다.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
import threading

from app import search as _ai_path  # noqa: F401  (puts ai/ on the import path)
from app.search.service import SearchQuery, SearchService, SearchUnavailable

from rag_service.answer import (ANSWERED, NO_EVIDENCE, NOT_REQUESTED, UNAVAILABLE, AnswerGenerator,
                                GroundedAnswer)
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


class AnswerService:
    def __init__(self, search: SearchService, router: JevRouter | None, generator: AnswerGenerator | None,
                 enabled: bool = True, evidence=extract_evidence):
        self.search, self.router, self.generator, self.enabled = search, router, generator, enabled
        self._evidence = evidence

    def answer(self, session, actor, query: SearchQuery) -> AnswerResult:
        ctx = self.search.search_with_context(session, actor, query)  # 403/404/409/422/503 그대로 전파
        hits = ctx.result.hits
        if not self.enabled or self.router is None:
            decision = RouteDecision(DOCUMENT_SEARCH, "disabled", "FEATURE_DISABLED")
        else:
            decision = self.router.route(query.query_text)
        if decision.route != EVIDENCE_ANSWER:
            return AnswerResult(ctx.result.action_item_id, decision, hits, GroundedAnswer(NOT_REQUESTED))
        if not hits or ctx.retriever is None:
            return AnswerResult(ctx.result.action_item_id, decision, hits, GroundedAnswer(NO_EVIDENCE, "NO_SEARCH_HITS"))
        try:
            evidence = self._evidence(ctx.retriever, query.query_text, ctx.scope, ctx.allowed, hits,
                                      self.search.runtime.page_source)
        except HitInconsistency as exc:
            logger.warning("evidence extraction inconsistent: %s", exc)
            return AnswerResult(ctx.result.action_item_id, decision, hits,
                                GroundedAnswer(UNAVAILABLE, "EVIDENCE_INCONSISTENT"))
        except Exception as exc:  # page source / encoder failure: keep the search result
            logger.exception("evidence extraction failed")
            return AnswerResult(ctx.result.action_item_id, decision, hits,
                                GroundedAnswer(UNAVAILABLE, f"EVIDENCE_FAILED:{type(exc).__name__}"))
        if self.generator is None:
            answer = GroundedAnswer(UNAVAILABLE, "NOT_CONFIGURED")
        else:
            answer = self.generator.generate(query.query_text, evidence)
        hit_refs = {h.document for h in hits}
        if answer.status == ANSWERED and any(c.document not in hit_refs for c in answer.citations):
            answer = GroundedAnswer(NO_EVIDENCE, "CITATION_OUTSIDE_TOP5")  # defense in depth
        logger.info("search/answer route=%s source=%s reason=%s confidence=%s answer=%s/%s evidence=%d",
                    decision.route, decision.source, decision.reason, decision.confidence, answer.status,
                    answer.reason, len(evidence))
        return AnswerResult(ctx.result.action_item_id, decision, hits, answer)


_lock = threading.Lock()
_parts: dict = {}


def build_answer_parts(environ=None) -> tuple[JevRouter, AnswerGenerator, bool]:
    env = os.environ if environ is None else environ
    enabled = (env.get(ENABLED_ENV) or "").strip().lower() == "true"
    return JevRouter.from_env(env), AnswerGenerator.from_env(env), enabled


def get_answer_parts():
    with _lock:
        if not _parts:
            _parts["value"] = build_answer_parts()
        return _parts["value"]


def reset_answer_parts() -> None:
    """Tests only."""
    with _lock:
        _parts.clear()


__all__ = ["AnswerService", "AnswerResult", "SearchUnavailable", "build_answer_parts", "get_answer_parts"]
