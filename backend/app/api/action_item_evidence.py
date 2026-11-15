"""자동 검색 API (담당: 최윤지) — ``POST /api/v1/action-items/{action_item_id}/auto-search``. PROPOSED (contracts §5-K).

- 요청 본문: ``{"audit_session_id": UUID}``만 받습니다 (모르는 칸 422). **검색어를 받지 않습니다** — 서버가 저장된 request_text를 씀.
- 응답: ``/api/v1/search/answer``(PR #154, PROPOSED §5-J)와 같은 칸 + ``query_source``·``request_text``·``scope``·
  ``gate_warnings``, 그리고 hits마다 ``section_path``. Top5는 ``/api/v1/search``와 같은 검색 코드·같은 순위입니다.
- 오류: ``/api/v1/search``와 같은 매핑 + 검증 게이트 차단은 409 ``INVALID_STATE_TRANSITION`` /
  ``details.reason = "AUTO_SEARCH_BLOCKED"`` / ``details.findings``.
- 답변·인용은 참고용이며 증빙 선택·Rule Engine·미리 검사·Release Gate·QA 판단 입력이 아닙니다.
- (PROPOSED, 백업 브랜치 ``backup/gpt-document-focus``) ``document_focus``: EVIDENCE_ANSWER이고 문서별 요약이 켜져 있으면
  hits와 **같은 순서·같은 DocRef**로 문서마다 상태와, 검증 통과(ANSWERED)일 때만 **소제목 출처 1개 + 요약 1개**
  (+ PDF 이동용 페이지). 소제목은 모델이 고르지 않고 서버가 근거 줄의 실제 위치로 정합니다(v2). 근거 원문은 내보내지 않습니다.
  그 외에는 빈 목록.
"""

from __future__ import annotations

from typing import Literal
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import NOT_FOUND, VALIDATION_ERROR, ApiError
from app.api.search import ANSWER_NOTICE, CitationOut, ClaimOut, DocRefOut, get_answer_service
from app.governance.audit_trail import ActorContext
from app.search.answer_service import AnswerService, get_focus_service
from app.search.evidence_service import AutoSearchBlocked, EvidenceService
from app.search.service import (SearchForbidden, SearchInvalidState, SearchNotFound, SearchUnavailable,
                                SearchValidationError)

router = APIRouter(route_class=TransactionalRoute, tags=["action-item evidence (최윤지, PROPOSED)"])


class EvidenceRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audit_session_id: uuid.UUID


class EvidenceHitOut(BaseModel):
    document: DocRefOut
    title: str
    snippet: str
    page: int
    section_path: str | None
    relevance_score: float
    rank: int


class ScopeOut(BaseModel):
    product_code: str | None
    lot_code: str | None
    change_number: str | None


class GateFindingOut(BaseModel):
    code: str
    severity: str
    field: str | None
    message: str


class FocusSourceOut(BaseModel):
    """(PROPOSED v3) 요약을 뒷받침하는 출처 하나 — 서버가 근거 줄 위치로 정한 실제 소제목(null = 문서 머리말)·페이지."""
    section_path: str | None
    page: int


class DocumentFocusOut(BaseModel):
    """(PROPOSED) Top5 문서 하나의 근거 요약. hits[i]와 같은 문서. 검증 통과(ANSWERED)일 때만 채움.
    v3: ``sources``가 요약을 뒷받침하는 출처 목록(복수, 문서 순서). ``section_path``·``page``는 첫 출처(v2 하위 호환).
    ``answer_scope``: 요청 항목을 모두 근거로 확인하면 FULL, 일부면 PARTIAL(화면 '일부 답변') — 서버가 정함."""
    document: DocRefOut
    status: Literal["ANSWERED", "NO_EVIDENCE", "UNVERIFIED", "UNAVAILABLE"]
    reason: str | None
    section_path: str | None
    page: int | None
    summary: str | None
    answer_scope: Literal["FULL", "PARTIAL"] | None = None
    sources: list[FocusSourceOut] = []


class ActionItemEvidenceOut(BaseModel):
    action_item_id: uuid.UUID
    query_source: Literal["REQUEST_TEXT"]
    request_text: str
    scope: ScopeOut
    gate_warnings: list[GateFindingOut]
    route: Literal["DOCUMENT_SEARCH", "EVIDENCE_ANSWER"]
    route_source: Literal["jev", "fallback", "disabled"]
    hits: list[EvidenceHitOut]
    answer_status: Literal["NOT_REQUESTED", "ANSWERED", "NO_EVIDENCE", "UNAVAILABLE"]
    answer_reason: str | None
    grounded_answer: str | None
    claims: list[ClaimOut]
    citations: list[CitationOut]
    notice: str
    document_focus: list[DocumentFocusOut] = []  # (PROPOSED) 비어 있으면 기능 꺼짐·DOCUMENT_SEARCH·결과 없음


def get_evidence_service(answers: AnswerService = Depends(get_answer_service)) -> EvidenceService:
    # 문서별 요약은 자동 검색(/auto-search)에서만 — /search/answer(§5-J)는 그대로 (불필요한 모델 호출 방지)
    if answers.focus is None:
        answers.focus = get_focus_service()
    return EvidenceService(answers)


def _doc(ref) -> DocRefOut:
    return DocRefOut(document_id=ref.document_id, version=ref.version, sha256=ref.sha256)


@router.post("/action-items/{action_item_id}/auto-search", response_model=ActionItemEvidenceOut)
def action_item_evidence(action_item_id: uuid.UUID, body: EvidenceRequestIn, db: Session = Depends(get_db),
                         actor: ActorContext = Depends(get_actor),
                         service: EvidenceService = Depends(get_evidence_service)) -> ActionItemEvidenceOut:
    try:
        out = service.run(db, actor, action_item_id, body.audit_session_id)
    except AutoSearchBlocked as exc:
        raise ApiError(409, "INVALID_STATE_TRANSITION", f"자동 검색을 할 수 없습니다: {exc}",
                       {"reason": "AUTO_SEARCH_BLOCKED", "findings": exc.gate.by_severity("BLOCKING"),
                        "warnings": exc.gate.by_severity("WARNING")}) from exc
    except SearchUnavailable as exc:
        raise ApiError(503, "SEARCH_UNAVAILABLE", str(exc), {"reason": exc.reason}) from exc
    except SearchForbidden as exc:
        raise ApiError(403, "ACCESS_DENIED", str(exc)) from exc
    except SearchNotFound as exc:
        raise ApiError(404, NOT_FOUND, str(exc)) from exc
    except SearchValidationError as exc:
        raise ApiError(422, VALIDATION_ERROR, str(exc)) from exc
    except SearchInvalidState as exc:
        raise ApiError(409, "INVALID_STATE_TRANSITION", str(exc)) from exc
    r, a = out.answer, out.answer.answer
    return ActionItemEvidenceOut(
        action_item_id=r.action_item_id, query_source="REQUEST_TEXT", request_text=out.request_text,
        scope=ScopeOut(**out.scope),
        gate_warnings=[GateFindingOut(**f.as_dict()) for f in out.gate.findings if f.severity != "BLOCKING"],
        route=r.route.route, route_source=r.route.source,
        hits=[EvidenceHitOut(document=_doc(h.document), title=h.title, snippet=h.snippet, page=h.page,
                             section_path=out.hit_sections.get((h.document, h.page)), relevance_score=h.relevance_score,
                             rank=h.rank)
              for h in r.hits],
        answer_status=a.status, answer_reason=a.reason, grounded_answer=a.text,
        claims=[ClaimOut(statement=c.statement, citation_id=c.citation_id) for c in a.claims],
        citations=[CitationOut(citation_id=c.citation_id, title=c.title, page=c.page, section_path=c.section_path, quote=c.quote,
                               document=_doc(c.document)) for c in a.citations],
        notice=ANSWER_NOTICE,
        document_focus=[DocumentFocusOut(document=_doc(f.document), status=f.status, reason=f.reason,
                                         section_path=f.section_path, page=f.page, summary=f.summary,
                                         answer_scope=f.answer_scope,
                                         sources=[FocusSourceOut(section_path=s.section_path, page=s.page)
                                                  for s in getattr(f, "sources", ())])
                        for f in r.focus])
