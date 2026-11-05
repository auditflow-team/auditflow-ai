"""PDF 파서 (담당: 최윤지) — contracts §5-F.

페이지별 원문을 미리 파싱해 저장하고, `get_document_pages(ref)`로 돌려줍니다.
검색과 Context Checker가 같은 결과를 씁니다.
"""

from pdf_parser.errors import (
    DocumentFileNotFoundError,
    DocumentHashMismatchError,
    DocumentNotParsedError,
    DocumentVersionMismatchError,
    ParserError,
    PdfParseError,
)
from pdf_parser.extract import PARSER_VERSION
from pdf_parser.models import DocRef, ParsedDocument, ParsedPage
from pdf_parser.service import PdfPageService
from pdf_parser.store import InMemoryPageStore, JsonDirPageStore, PageStore

__all__ = [
    "PARSER_VERSION",
    "DocRef",
    "DocumentFileNotFoundError",
    "DocumentHashMismatchError",
    "DocumentNotParsedError",
    "DocumentVersionMismatchError",
    "InMemoryPageStore",
    "JsonDirPageStore",
    "PageStore",
    "ParsedDocument",
    "ParsedPage",
    "ParserError",
    "PdfPageService",
    "PdfParseError",
]
