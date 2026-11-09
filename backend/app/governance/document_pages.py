"""DB `document_pages` 읽기 (담당: 신예림, contracts §5-F 최종 저장소). 적재(PDF → document_pages)는 최윤지.

증빙 제출의 본문 검사(Context Checker)와 검색(최윤지)이 같은 함수로 페이지별 원문을 읽습니다.
    load_document_pages(session, ref) -> list[StoredPage]      # page 오름차순
    db_page_source(session)                                  # Context Checker의 page_source로 넘김

지키는 것 (2026-11-09 최윤지 확인 요청 4가지)
1. 문서 ID·페이지: (document_id, document_sha256, page)가 기본 키이고, 돌려주는 페이지는 1부터 빠짐없이 이어져야 합니다.
   중간이 빠져 있으면 IncompletePages — 일부 페이지만 보고 '누락 없음'으로 판정하지 않게.
2. 버전·본문 일치: 등록된 문서(documents)의 버전·해시가 요청 DocRef와 같아야 하고, 그 해시로 파싱한 페이지만 읽습니다.
   다른 해시(예전 파일)의 페이지는 섞지 않습니다.
3. 권한: 이 함수는 권한을 보지 않습니다. 부르는 쪽이 먼저 확인합니다 (증빙: evidence._ensure_documents_allowed,
   검색: search_allowed_document_ids). 권한 없는 사람에게 본문을 돌려주지 않는 책임은 호출자에 있습니다.
4. 못 찾으면: 빈 목록이나 다른 텍스트로 대신하지 않고 PagesUnavailable 계열 예외를 냅니다.
   Context Checker는 이를 '본문을 받지 못함'(POTENTIAL_GAP)으로 남깁니다.
5. 파서 버전: 한 문서 버전의 페이지는 같은 parser_version이어야 합니다. 섞여 있으면(일부 페이지만 다시 파싱)
   MixedParserVersions — 서로 다른 파서 결과를 이어 붙여 판정하지 않게 (2026-11-09 최윤지 요청 반영).

document_pages에는 version·source_path가 없으므로, 버전은 documents의 현재 값과 대조하고 원본 PDF 파일은
읽지 않습니다 (최윤지 권장). 해시는 적재할 때 실제 파일 바이트로 계산해 검증한 값입니다.
파일 자체의 해시 확인은 Release Gate·파일 열람이 따로 합니다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentPage
from app.governance.context_checker import PageSource
from app.governance.rule_engine import DocRef


class PagesUnavailable(LookupError):
    """본문 페이지를 돌려줄 수 없음. 호출자는 판정을 보류해야 합니다."""


class PagesNotStored(PagesUnavailable):
    """그 문서 버전(해시)의 페이지가 아직 저장되지 않음."""


class StaleDocRef(PagesUnavailable):
    """요청 DocRef가 등록된 문서의 버전·해시와 다름."""


class IncompletePages(PagesUnavailable):
    """페이지 번호가 1부터 이어지지 않음 (일부만 저장됨)."""


class MixedParserVersions(PagesUnavailable):
    """한 문서 버전의 페이지가 서로 다른 parser_version으로 저장됨."""


@dataclass(frozen=True)
class StoredPage:
    """contracts §5-F ParsedPage 모양. document에는 요청 DocRef를 그대로 담습니다 (받는 쪽이 같은 값인지 비교)."""

    document: DocRef
    page: int
    text: str
    parser_version: str


def _as_uuid(value: object) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def _registered(session: Session, ref: DocRef) -> Document:
    try:
        doc = session.get(Document, _as_uuid(ref.document_id))
    except ValueError as exc:
        raise PagesNotStored(f"문서 ID 형식이 아닙니다: {ref.document_id!r}") from exc
    if doc is None:
        raise PagesNotStored(f"등록되지 않은 문서입니다: {ref.document_id}")
    if not ref.sha256 or (doc.version, doc.sha256) != (ref.version, ref.sha256):
        raise StaleDocRef(f"문서 {ref.document_id}: 요청 버전·해시가 등록된 값과 다릅니다")
    return doc


def load_document_pages(session: Session, ref: DocRef) -> list[StoredPage]:
    """요청 DocRef의 페이지별 원문을 page 오름차순으로 돌려줍니다. 못 찾으면 PagesUnavailable."""
    doc = _registered(session, ref)
    rows = list(session.scalars(
        select(DocumentPage).where(DocumentPage.document_id == doc.id, DocumentPage.document_sha256 == ref.sha256)
        .order_by(DocumentPage.page)
    ))  # fmt: skip
    if not rows:
        raise PagesNotStored(f"문서 {ref.document_id}({ref.version})의 본문 페이지가 아직 저장되지 않았습니다")
    numbers = [r.page for r in rows]
    if numbers != list(range(1, len(rows) + 1)):
        raise IncompletePages(f"문서 {ref.document_id}의 페이지 번호가 1부터 이어지지 않습니다: {numbers[:10]}")
    parsers = sorted({r.parser_version for r in rows})
    if len(parsers) != 1:
        raise MixedParserVersions(f"문서 {ref.document_id}의 페이지가 여러 파서 버전으로 저장돼 있습니다: {parsers}")
    return [StoredPage(ref, r.page, r.text, r.parser_version) for r in rows]


def db_page_source(session: Session) -> PageSource:
    """Context Checker·검색에 넘길 page_source. 같은 요청의 DB 세션으로 읽습니다."""
    return lambda ref: load_document_pages(session, ref)

