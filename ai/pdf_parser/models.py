"""파서가 주고받는 값 (contracts §1 DocRef, §5-F ParsedPage)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class DocRefLike(Protocol):
    """DocRef 모양이면 무엇이든 받습니다 (backend의 rule_engine.DocRef 등)."""

    document_id: object
    version: str
    sha256: str | None


@dataclass(frozen=True)
class DocRef:
    """contracts §1 DocRef. 세 필드 모두 필수."""

    document_id: object
    version: str
    sha256: str


@dataclass(frozen=True)
class ParsedPage:
    """contracts §5-F. page는 1부터, text는 PDF에서 추출한 원문 그대로."""

    document: DocRef
    page: int
    text: str
    parser_version: str


@dataclass(frozen=True)
class ParsedDocument:
    """문서 버전 1건의 파싱 결과 (저장 단위). pages는 page 오름차순."""

    document: DocRef
    source_path: str
    parser_version: str
    parsed_at: str  # ISO 8601 UTC
    pages: tuple[ParsedPage, ...]
