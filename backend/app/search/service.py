"""Search orchestration (contracts §5-A). Fail-closed on every missing dependency.

Order:
1. ACL provider missing -> ``SearchUnavailable("ACL_NOT_CONFIGURED")`` **before** any DB read. Never an empty result.
2. Search runtime missing (corpus, query encoder, page source) -> ``SearchUnavailable("SEARCH_NOT_CONFIGURED")``.
3. Allowed documents = the ACL provider (``app.governance.acl.search_allowed_document_ids``, 신예림), decided
   **before** the Action Item checks of step 4, before the corpus is touched and before BM25 / dense ranking.
   The ACL runs first so that an actor it denies gets the same 403 whether or not the Action Item exists
   (no 403/404/422/409 existence oracle). If the Action Item is missing, the ACL receives an unsaved
   placeholder built from the requested ids (never added to the session); if a future ACL policy denies the
   placeholder, a registered actor gets 403 instead of 404 (fail-closed).
   - ``AclDenied`` (unregistered actor etc.) -> ``SearchForbidden`` (API 403 ``ACCESS_DENIED``), nothing searched
     or recorded. Never turned into an empty result.
   - an empty set (registered, nothing allowed) -> ``hits=[]`` without touching the corpus (contracts §5-A).
   - anything else that is not a set of UUIDs, or an ACL error -> ``SearchUnavailable("ACL_FAILED")``.
4. Action Item (only for actors the ACL accepted): not found -> 404, other audit session -> 422, status not
   ASSIGNED/COLLECTING -> 409.
5. Scope = the Action Item's product / Lot / change number (contracts §3.1, §5-A; same fields as the Rule Engine).
6. Retrieval with the allowed set as a mask on both BM25 and dense candidates + hit validation. A corpus that the
   running encoder is not compatible with (``EncoderIncompatible`` from the runtime's build step, e.g. after a
   re-index) -> ``SearchUnavailable("SEARCH_NOT_CONFIGURED")`` (cause kept server-side); any other corpus / encoder /
   page / consistency failure -> ``SearchUnavailable("SEARCH_FAILED")``.
7. ``SEARCH_EXECUTED`` recorded through the Audit Trail interface (payload PROPOSED in contracts §5-A).

The actor comes from the MOCK ``get_actor`` headers (contracts §1·§9 TBD). This module makes no authorization
decision of its own: it passes the actor to the ACL module and to the Audit Trail record only.
"""

from collections.abc import Callable
from dataclasses import dataclass
import logging
import uuid

from app.db.enums import ActionItemStatus
from app.db.models import ActionItem
from app.governance.acl import AclDenied
from app.governance.audit_trail import ActorContext, EventType, record_event

from app import search as _ai_path  # noqa: F401  (puts ai/ on the import path)
from rag_service.compat import EncoderIncompatible
from rag_service.corpus import CorpusUnavailable
from rag_service.hits import HitInconsistency, search_hits
from rag_step2.scope import Scope

logger = logging.getLogger(__name__)

SEARCHABLE = frozenset({ActionItemStatus.ASSIGNED.value, ActionItemStatus.COLLECTING.value})

# (session, actor, action item) -> allowed document ids (contracts §5-A PROPOSED, 신예림):
# app.governance.acl.search_allowed_document_ids. Raises AclDenied for actors it does not know.
AclProvider = Callable[[object, ActorContext, ActionItem], frozenset[uuid.UUID]]


class SearchError(Exception):
    pass


class SearchUnavailable(SearchError):
    """503 ``SEARCH_UNAVAILABLE``. ``reason`` goes to ``details.reason`` (contracts §2 values); ``cause`` is a
    server-side detail for logs and tests only (e.g. ``MODEL_MISMATCH``), never sent to clients."""

    def __init__(self, reason: str, message: str, cause: str | None = None):
        super().__init__(message)
        self.reason = reason
        self.cause = cause


class SearchForbidden(SearchError):
    """The ACL refused to compute a scope for this actor (AclDenied). Not an empty result."""


class SearchNotFound(SearchError):
    pass


class SearchValidationError(SearchError):
    pass


class SearchInvalidState(SearchError):
    pass


@dataclass(frozen=True)
class SearchQuery:
    audit_session_id: uuid.UUID
    action_item_id: uuid.UUID
    query_text: str
    top_k: int = 5


@dataclass(frozen=True)
class SearchResult:
    action_item_id: uuid.UUID
    hits: list


@dataclass(frozen=True)
class SearchContext:
    """``search_with_context`` 결과: 계약 결과 + 그 결과를 만든 ACL 허용 범위·Scope·retriever (내부 전용, API로 내보내지 않음)."""
    result: SearchResult
    scope: Scope
    allowed: frozenset
    retriever: object | None  # None when the ACL allowed nothing (corpus not touched)


@dataclass(frozen=True)
class SearchRuntime:
    corpus_cache: object  # rag_service.corpus.CorpusCache building an AclRetriever
    page_source: Callable | None  # contracts §5-F get_document_pages


def read_action_item(session, action_item_id: uuid.UUID):
    """Direct read registered in contracts §8 (최윤지: action_items id, status, product/lot/change)."""
    return session.get(ActionItem, action_item_id)


def record_search(session, actor: ActorContext, item, query: SearchQuery, scope: Scope, hits) -> None:
    record_event(session, event_type=EventType.SEARCH_EXECUTED, actor=actor, entity_type="action_item",
                 entity_id=item.id, audit_session_id=item.audit_session_id,
                 payload={"query_text": query.query_text, "top_k": query.top_k, "scope": scope.as_dict(),
                          "hits": [h.document for h in hits]})


def _placeholder(query: SearchQuery) -> ActionItem:
    """Unsaved stand-in for a missing Action Item, only so the ACL can decide on the actor. Never added to a session."""
    return ActionItem(id=query.action_item_id, audit_session_id=query.audit_session_id)


class SearchService:
    def __init__(self, acl: AclProvider | None = None, runtime: SearchRuntime | None = None,
                 reader=read_action_item, recorder=record_search):
        self.acl, self.runtime, self.reader, self.recorder = acl, runtime, reader, recorder

    def search(self, session, actor: ActorContext, query: SearchQuery) -> SearchResult:
        return self.search_with_context(session, actor, query).result

    def search_with_context(self, session, actor: ActorContext, query: SearchQuery) -> "SearchContext":
        """``search()``와 같은 순서·검사·기록. 근거 답변(app.search.answer_service)이 같은 ACL 허용 범위·Scope·
        retriever를 재사용하도록 함께 돌려줍니다. 검색 결과·기록은 ``search()``와 동일합니다."""
        if self.acl is None:
            raise SearchUnavailable("ACL_NOT_CONFIGURED", "검색 ACL 제공자가 설정되지 않아 검색을 차단합니다 (contracts §5-A)")
        if self.runtime is None or self.runtime.corpus_cache is None or self.runtime.page_source is None:
            raise SearchUnavailable("SEARCH_NOT_CONFIGURED", "검색 코퍼스·질의 임베딩·페이지 원문 출처가 설정되지 않았습니다")
        if not query.query_text.strip():
            raise SearchValidationError("query_text가 비어 있습니다")
        item = self.reader(session, query.action_item_id)
        # ACL before any Action Item check: a denied actor cannot tell existing from missing Action Items.
        allowed = self._allowed_documents(session, actor, item if item is not None else _placeholder(query))
        if item is None:
            raise SearchNotFound(f"Action Item {query.action_item_id}이(가) 없습니다")
        if item.audit_session_id != query.audit_session_id:
            raise SearchValidationError("audit_session_id가 Action Item의 감사 세션과 다릅니다")
        if item.status not in SEARCHABLE:
            raise SearchInvalidState(f"Action Item이 {item.status} 상태라 검색할 수 없습니다 (ASSIGNED·COLLECTING만 가능)")
        scope = Scope(item.product_code, item.lot_code, item.change_number)
        retriever = None
        try:
            if allowed:
                retriever, _ = self.runtime.corpus_cache.get()
                hits = search_hits(retriever, query.query_text, scope, allowed, query.top_k, self.runtime.page_source)
            else:
                hits = []  # registered actor with nothing allowed: empty result, corpus not touched
        except EncoderIncompatible as exc:  # the (re)loaded corpus does not match the running encoder: settings
            logger.error("search encoder/corpus incompatible (%s): %s", exc.reason, exc)
            raise SearchUnavailable("SEARCH_NOT_CONFIGURED", "검색 인코더와 저장된 코퍼스가 호환되지 않아 검색을 차단합니다",
                                    cause=exc.reason) from exc
        except (CorpusUnavailable, HitInconsistency) as exc:
            logger.warning("search failed: %s", exc)
            raise SearchUnavailable("SEARCH_FAILED", "검색을 수행하지 못했습니다", cause=type(exc).__name__) from exc
        except Exception as exc:  # encoder / page source failures: do not return partial or guessed results
            logger.exception("search failed")
            raise SearchUnavailable("SEARCH_FAILED", "검색을 수행하지 못했습니다", cause=type(exc).__name__) from exc
        self.recorder(session, actor, item, query, scope, hits)
        return SearchContext(SearchResult(item.id, hits), scope, allowed, retriever)

    def check_access(self, session, actor: ActorContext, action_item_id: uuid.UUID, audit_session_id: uuid.UUID):
        """검색 전에 같은 순서로 권한·Action Item을 확인하고 Action Item을 돌려줍니다 (자동 검색 API용, STEP 5).

        순서는 ``search_with_context``와 같습니다: ACL(403) → 없음(404) → 다른 세션(422) → 상태(409).
        거부된 요청 주체는 Action Item이 있는지 알 수 없습니다. 검색·기록은 하지 않습니다.
        """
        if self.acl is None:
            raise SearchUnavailable("ACL_NOT_CONFIGURED", "검색 ACL 제공자가 설정되지 않아 검색을 차단합니다 (contracts §5-A)")
        item = self.reader(session, action_item_id)
        placeholder = ActionItem(id=action_item_id, audit_session_id=audit_session_id)
        self._allowed_documents(session, actor, item if item is not None else placeholder)
        if item is None:
            raise SearchNotFound(f"Action Item {action_item_id}이(가) 없습니다")
        if item.audit_session_id != audit_session_id:
            raise SearchValidationError("audit_session_id가 Action Item의 감사 세션과 다릅니다")
        if item.status not in SEARCHABLE:
            raise SearchInvalidState(f"Action Item이 {item.status} 상태라 검색할 수 없습니다 (ASSIGNED·COLLECTING만 가능)")
        return item

    def _allowed_documents(self, session, actor: ActorContext, item) -> frozenset[uuid.UUID]:
        try:
            allowed = self.acl(session, actor, item)
        except AclDenied as exc:
            raise SearchForbidden(str(exc)) from exc
        except Exception as exc:  # ACL / DB failure: block, do not guess a scope
            logger.exception("search ACL failed")
            raise SearchUnavailable("ACL_FAILED", "검색 권한 범위를 계산하지 못했습니다") from exc
        if not isinstance(allowed, (set, frozenset)) or not all(isinstance(d, uuid.UUID) for d in allowed):
            logger.error("search ACL returned %s, expected a set of UUIDs", type(allowed).__name__)
            raise SearchUnavailable("ACL_FAILED", "검색 권한 범위 형식이 계약과 다릅니다")
        return frozenset(allowed)
