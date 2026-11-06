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

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import NOT_FOUND, VALIDATION_ERROR, ApiError
from app.governance.acl import search_allowed_document_ids
from app.governance.audit_trail import ActorContext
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
    if not body.query_text.strip():
        raise ApiError(422, VALIDATION_ERROR, "query_text가 비어 있습니다")
    try:
        result = service.search(db, actor, SearchQuery(body.audit_session_id, body.action_item_id,
                                                       body.query_text, body.top_k))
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
    return SearchResponseOut(action_item_id=result.action_item_id, hits=[
        SearchHitOut(document=DocRefOut(document_id=h.document.document_id, version=h.document.version,
                                        sha256=h.document.sha256),
                     title=h.title, snippet=h.snippet, page=h.page, relevance_score=h.relevance_score, rank=h.rank)
        for h in result.hits])
