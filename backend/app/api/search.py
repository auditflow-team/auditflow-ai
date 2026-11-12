"""검색 API 라우터 (담당: 최윤지) — contracts §5-A ``POST /api/v1/search``.

Registered in ``app.main.ROUTERS`` (served at ``POST /api/v1/search``). The actor comes from the common
``get_actor`` (people registry). The service uses the search ACL
(``app.governance.acl``, 신예림) and the search runtime from ``app.search.runtime`` (CPU BGE-M3 query encoder +
operational corpus + compatibility check + temporary page source). When the runtime is not configured or cannot be
built, every request gets 503 ``SEARCH_UNAVAILABLE`` with ``details.reason = "SEARCH_NOT_CONFIGURED"`` — never a
normal empty result.

- Request: unknown fields are rejected (422). ``evidence_type_codes`` / ``department_codes`` are accepted and
  not used for search (contracts §5-A). Scope is read from the Action Item, never from the request.
- ACL: an actor the ACL does not know (``AclDenied``) -> 403 ``ACCESS_DENIED``. A known actor with no allowed
  document -> 200 with ``hits: []``. Headers are MOCK (no login), but ``get_actor`` verifies them against ``people``.
- Response: ``action_item_id``, ``hits[]`` with ``document`` (DocRef), ``title``, ``snippet``, ``page``,
  ``relevance_score``, ``rank`` only — no eligibility / approval / recommendation fields.
"""

from __future__ import annotations

from typing import Literal
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import NOT_FOUND, VALIDATION_ERROR, ApiError
from app.governance.acl import search_allowed_document_ids
from app.governance.audit_trail import ActorContext
from app.search.answer_service import AnswerService, get_answer_parts
from app.search.runtime import get_search_runtime
from app.search.service import (SearchForbidden, SearchInvalidState, SearchNotFound, SearchQuery, SearchService,
                                SearchUnavailable, SearchValidationError)

router = APIRouter(route_class=TransactionalRoute, tags=["search"])


class SearchRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audit_session_id: uuid.UUID
    action_item_id: uuid.UUID
    query_text: str
    evidence_type_codes: list[str] | None = None  # accepted, not used for search (contracts §5-A)
    department_codes: list[str] | None = None  # accepted, not used for search or access (contracts §5-A)
    top_k: int = Field(default=5, ge=1, le=5)


class DocRefOut(BaseModel):
    document_id: uuid.UUID
    version: str
    sha256: str


class SearchHitOut(BaseModel):
    document: DocRefOut
    title: str
    snippet: str
    page: int
    relevance_score: float
    rank: int


class SearchResponseOut(BaseModel):
    action_item_id: uuid.UUID
    hits: list[SearchHitOut]


def get_search_service() -> SearchService:
    """FastAPI dependency: the real ACL + the process-wide search runtime (``app.search.runtime``).

    If the runtime cannot be built (settings missing, encoder not loadable, page storage missing), ``runtime`` is
    ``None`` and every request gets 503 ``SEARCH_NOT_CONFIGURED`` — never an empty result. The cause is logged.
    """
    return SearchService(acl=search_allowed_document_ids, runtime=get_search_runtime())


@router.post("/search", response_model=SearchResponseOut)
def search(body: SearchRequestIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor),
           service: SearchService = Depends(get_search_service)) -> SearchResponseOut:
    result = _call(body, lambda q: service.search(db, actor, q))
    return SearchResponseOut(action_item_id=result.action_item_id, hits=[_hit_out(h) for h in result.hits])


def _hit_out(h) -> SearchHitOut:
    return SearchHitOut(document=DocRefOut(document_id=h.document.document_id, version=h.document.version,
                                           sha256=h.document.sha256),
                        title=h.title, snippet=h.snippet, page=h.page, relevance_score=h.relevance_score, rank=h.rank)


def _call(body: SearchRequestIn, run):
    """Shared by /search and /search/answer: same validation and the same contract error mapping."""
    if not body.query_text.strip():
        raise ApiError(422, VALIDATION_ERROR, "query_text가 비어 있습니다")
    try:
        return run(SearchQuery(body.audit_session_id, body.action_item_id, body.query_text, body.top_k))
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


# ---------- POST /api/v1/search/answer — PROPOSED (contracts §5-J) ----------

ANSWER_NOTICE = ("AI 참고 답변입니다. 인용한 문서·페이지 원문을 직접 확인하세요. "
                 "증빙 적격성·승인·제출 가능 여부 판단이 아닙니다.")


class CitationOut(BaseModel):
    citation_id: str
    document: DocRefOut
    title: str
    page: int
    section_path: str | None
    quote: str  # verbatim excerpt of the cited page (whitespace-normalized), never generated


class ClaimOut(BaseModel):
    statement: str
    citation_id: str


class SearchAnswerOut(BaseModel):
    action_item_id: uuid.UUID
    route: Literal["DOCUMENT_SEARCH", "EVIDENCE_ANSWER"]
    route_source: Literal["jev", "fallback", "disabled"]
    hits: list[SearchHitOut]  # identical to POST /api/v1/search for the same request
    answer_status: Literal["NOT_REQUESTED", "ANSWERED", "NO_EVIDENCE", "UNAVAILABLE"]
    answer_reason: str | None
    grounded_answer: str | None
    claims: list[ClaimOut]
    citations: list[CitationOut]
    notice: str


def get_answer_service() -> AnswerService:
    """Same search service as /search + router/generator from the environment (disabled unless configured)."""
    router_, generator, enabled = get_answer_parts()
    return AnswerService(get_search_service(), router_, generator, enabled)


@router.post("/search/answer", response_model=SearchAnswerOut)
def search_answer(body: SearchRequestIn, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor),
                  service: AnswerService = Depends(get_answer_service)) -> SearchAnswerOut:
    result = _call(body, lambda q: service.answer(db, actor, q))
    a = result.answer
    return SearchAnswerOut(
        action_item_id=result.action_item_id, route=result.route.route, route_source=result.route.source,
        hits=[_hit_out(h) for h in result.hits], answer_status=a.status, answer_reason=a.reason,
        grounded_answer=a.text, claims=[ClaimOut(statement=c.statement, citation_id=c.citation_id) for c in a.claims],
        citations=[CitationOut(citation_id=c.citation_id, title=c.title, page=c.page, section_path=c.section_path,
                               quote=c.quote, document=DocRefOut(document_id=c.document.document_id,
                                                                 version=c.document.version,
                                                                 sha256=c.document.sha256))
                   for c in a.citations],
        notice=ANSWER_NOTICE)
