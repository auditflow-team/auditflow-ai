"""파싱(미리 저장)과 조회 — contracts §5-F (담당: 최윤지).

    service = PdfPageService(JsonDirPageStore("storage/parsed_pages"))
    service.parse_document(path, document_id, version)        # 미리 파싱해 저장
    service.get_document_pages(ref) -> list[ParsedPage]        # §5-F 조회

`service.get_document_pages`는 Context Checker의 `page_source`로 그대로 넘길 수 있습니다
(`submit_evidence(..., page_source=service.get_document_pages)`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pdf_parser.errors import (
    DocumentFileNotFoundError,
    DocumentHashMismatchError,
    DocumentNotParsedError,
    DocumentVersionMismatchError,
)
from pdf_parser.extract import PARSER_VERSION, extract_page_texts, sha256_bytes
from pdf_parser.models import DocRef, DocRefLike, ParsedDocument, ParsedPage
from pdf_parser.store import PageStore


class PdfPageService:
    def __init__(self, store: PageStore) -> None:
        self.store = store

    def parse_document(self, path: str | Path, document_id: object, version: str) -> ParsedDocument:
        """PDF 1건을 페이지별로 파싱해 저장합니다. 해시는 실제 파일 바이트로 계산합니다."""
        path = Path(path)
        data = path.read_bytes()
        doc = DocRef(document_id, version, sha256_bytes(data))
        texts = extract_page_texts(data)
        pages = tuple(ParsedPage(doc, no, text, PARSER_VERSION) for no, text in enumerate(texts, start=1))
        parsed = ParsedDocument(
            document=doc,
            source_path=str(path.resolve()),
            parser_version=PARSER_VERSION,
            parsed_at=datetime.now(UTC).isoformat(),
            pages=pages,
        )
        self.store.save(parsed)
        return parsed

    def get_document_pages(self, ref: DocRefLike) -> list[ParsedPage]:
        """미리 저장한 페이지별 원문을 page 오름차순으로 돌려줍니다. 호출할 때 다시 파싱하지 않습니다.

        빈 리스트로 대신하지 않고 오류를 냅니다:
        - 한 번도 파싱하지 않은 문서 → DocumentNotParsedError
        - 원본 파일이 없어 실제 해시를 확인할 수 없음 → DocumentFileNotFoundError
        - ref.sha256 ≠ 실제 파일 SHA-256 → DocumentHashMismatchError
        - 실제 파일이 마지막 파싱 뒤에 바뀌어 그 해시의 결과가 없음 → DocumentNotParsedError
        - 해시는 같지만 version이 다름 → DocumentVersionMismatchError

        돌려주는 ParsedPage.document에는 요청 ref의 값을 그대로 담습니다
        (받는 쪽이 document_id의 타입까지 비교하기 때문, 예: uuid.UUID).
        """
        doc_key = str(ref.document_id)
        last = self.store.latest(doc_key)
        if last is None:
            raise DocumentNotParsedError(f"문서 {doc_key}는 아직 파싱되지 않았습니다")

        source = Path(last.source_path)
        if not source.is_file():
            raise DocumentFileNotFoundError(f"문서 {doc_key}의 원본 파일이 없습니다: {source}")
        actual = sha256_bytes(source.read_bytes())
        if not ref.sha256 or ref.sha256 != actual:
            raise DocumentHashMismatchError(ref.document_id, ref.sha256, actual)

        parsed = self.store.get(doc_key, actual)
        if parsed is None:
            raise DocumentNotParsedError(f"문서 {doc_key}의 현재 파일(sha256 {actual})은 아직 파싱되지 않았습니다")
        if parsed.document.version != ref.version:
            raise DocumentVersionMismatchError(
                f"문서 {doc_key}의 버전이 다릅니다: 요청 {ref.version}, 파싱할 때 {parsed.document.version}"
            )

        echoed = DocRef(ref.document_id, ref.version, ref.sha256)
        return [ParsedPage(echoed, p.page, p.text, p.parser_version) for p in sorted(parsed.pages, key=lambda p: p.page)]
