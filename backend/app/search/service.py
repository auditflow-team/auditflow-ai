"""Search orchestration (contracts §5-A). Fail-closed on every missing dependency.

Order:
1. ACL provider missing -> ``SearchUnavailable("ACL_NOT_CONFIGURED")`` **before** any DB read. ACL is not
   implemented (allowed-scope format TBD, contracts §9, 신예림). This is an explicit error, never an empty result.
2. Search runtime missing (corpus, query encoder, page source) -> ``SearchUnavailable("SEARCH_NOT_CONFIGURED")``.
3. Action Item: not found -> 404, other audit session -> 422, status not ASSIGNED/COLLECTING -> 409.
4. Scope = the Action Item's product / Lot / change number (contracts §3.1, §5-A; same fields as the Rule Engine).
5. Allowed documents = the ACL provider's decision. An *implemented* ACL that allows nothing yields ``hits=[]``
   (contracts §5-A "허용 범위가 비어 있음 → 빈 hits").
6. Retrieval + hit validation; any corpus / encoder / consistency failure -> ``SearchUnavailable("SEARCH_FAILED")``.
7. ``SEARCH_EXECUTED`` recorded through the Audit Trail interface (payload PROPOSED in contracts §5-A).

The mock actor from ``get_actor`` is never used for an authorization decision here; it is only passed to the
ACL provider (which must verify it) and to the Audit Trail record.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import logging
import uuid

from app.db.enums import ActionItemStatus
from app.db.models import ActionItem
from app.governance.audit_trail import ActorContext, EventType, record_event

from app import search as _ai_path  # noqa: F401  (puts ai/ on the import path)
from rag_service.corpus import CorpusUnavailable
from rag_service.hits import HitInconsistency, search_hits
from rag_step2.scope import Scope

logger = logging.getLogger(__name__)

SEARCHABLE = frozenset({ActionItemStatus.ASSIGNED.value, ActionItemStatus.COLLECTING.value})

# (session, actor, action item) -> allowed document ids. Provided by the ACL module (신예림) once agreed.
AclProvider = Callable[[object, ActorContext, ActionItem], Iterable[uuid.UUID]]


class SearchError(Exception):
    pass


class SearchUnavailable(SearchError):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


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


class SearchService:
    def __init__(self, acl: AclProvider | None = None, runtime: SearchRuntime | None = None,
                 reader=read_action_item, recorder=record_search):
        self.acl, self.runtime, self.reader, self.recorder = acl, runtime, reader, recorder

    def search(self, session, actor: ActorContext, query: SearchQuery) -> SearchResult:
        if self.acl is None:
            raise SearchUnavailable("ACL_NOT_CONFIGURED", "검색 ACL이 아직 구현·합의되지 않아 검색을 차단합니다 (contracts §5-A, §9)")
        if self.runtime is None or self.runtime.corpus_cache is None or self.runtime.page_source is None:
            raise SearchUnavailable("SEARCH_NOT_CONFIGURED", "검색 코퍼스·질의 임베딩·페이지 원문 출처가 설정되지 않았습니다")
        if not query.query_text.strip():
            raise SearchValidationError("query_text가 비어 있습니다")
        item = self.reader(session, query.action_item_id)
        if item is None:
            raise SearchNotFound(f"Action Item {query.action_item_id}이(가) 없습니다")
        if item.audit_session_id != query.audit_session_id:
            raise SearchValidationError("audit_session_id가 Action Item의 감사 세션과 다릅니다")
        if item.status not in SEARCHABLE:
            raise SearchInvalidState(f"Action Item이 {item.status} 상태라 검색할 수 없습니다 (ASSIGNED·COLLECTING만 가능)")
        scope = Scope(item.product_code, item.lot_code, item.change_number)
        allowed = set(self.acl(session, actor, item))
        try:
            retriever, _ = self.runtime.corpus_cache.get()
            hits = (search_hits(retriever, query.query_text, scope, allowed, query.top_k, self.runtime.page_source)
                    if allowed else [])
        except (CorpusUnavailable, HitInconsistency) as exc:
            logger.warning("search failed: %s", exc)
            raise SearchUnavailable("SEARCH_FAILED", "검색을 수행하지 못했습니다") from exc
        except Exception as exc:  # encoder / page source failures: do not return partial or guessed results
            logger.exception("search failed")
            raise SearchUnavailable("SEARCH_FAILED", "검색을 수행하지 못했습니다") from exc
        self.recorder(session, actor, item, query, scope, hits)
        return SearchResult(item.id, hits)
