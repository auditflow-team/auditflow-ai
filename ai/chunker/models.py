"""청크 (DB document_chunks의 텍스트·위치 부분과 같은 이름). 임베딩은 다음 단계에서 붙입니다."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class DocRefLike(Protocol):
    document_id: object
    version: str
    sha256: str | None


class ParsedPageLike(Protocol):
    """pdf_parser.ParsedPage 모양 (contracts §5-F)."""

    document: DocRefLike
    page: int
    text: str
    parser_version: str


@dataclass(frozen=True)
class Chunk:
    """검색 청크 1개.

    - text: 원문 그대로의 연속 구간. 한 문서의 청크 text를 chunk_index 순서로 이으면 원문 전체와 같습니다.
    - index_text: 검색 색인용 텍스트. 지금은 규칙으로만 만듭니다 (반복 머리글·바닥글 제외). LLM 문맥은 넣지 않습니다.
    - char_start·char_end: 문서 원문(페이지 text를 순서대로 이은 문자열) 안의 위치. DB에는 저장하지 않고 검증·인용에 씁니다.
    """

    document_id: object
    document_sha256: str
    chunk_index: int  # 0부터
    page_start: int
    page_end: int
    section_path: str | None  # 예: "4. 조사 및 원인 평가 > 4.2 원인 판정". 제목 앞 머리말과 Fixed-size는 None
    text: str
    index_text: str
    chunker_version: str
    char_start: int
    char_end: int
