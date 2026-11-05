"""파싱된 페이지 → 줄 단위 원문 (청커 공통)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from chunker.models import Chunk, ParsedPageLike


# 반복 머리글·바닥글 (더미 109건 분석, 2026-11-05). 페이지의 첫·마지막 비어 있지 않은 줄일 때만 해당합니다.
# 구조 처리(블록·제목 판정)에서는 모두 머리글·바닥글로 다룹니다.
PAGE_HEADER = re.compile(r"^\s*(DOC-\d{3}\s+\|\s+\S.*\s+\|\s+v\d+(\.\d+)*|AUDITFLOW AI\s+\|\s+SYNTHETIC QUALITY RECORD)\s*$")
PAGE_FOOTER = re.compile(r"^\s*(\S.*\|\s*)?(합성 예시 (데이터|문서)\s*[·|]\s*)?SIMULATION / NOT FOR REGULATORY USE(\s*\|)?\s*\d*\s*$")
# 그중 index_text에서 빼는 것은 식별 정보가 없는 고정 문구 줄뿐입니다. 문서번호·버전·변경번호가 든 줄
# (예: `DOC-036 | VR-0412 | v2.0`, `CHG-2507 | SIMULATION … | 2`)은 그 페이지 청크의 유일한 식별자일 수 있어 남깁니다.
BOILERPLATE = re.compile(
    r"^\s*(AUDITFLOW AI\s+\|\s+SYNTHETIC QUALITY RECORD"
    r"|(합성 예시 (데이터|문서)\s*[·|]\s*)?SIMULATION / NOT FOR REGULATORY USE\s*\d*)\s*$"
)


class ChunkingError(ValueError):
    """청크를 만들 수 없는 입력 (페이지 없음, 다른 문서가 섞임, 페이지 번호가 1부터 연속이 아님)."""


@dataclass(frozen=True)
class Line:
    page: int
    start: int  # 문서 원문 안 위치
    text: str  # 줄바꿈 포함 원문

    @property
    def end(self) -> int:
        return self.start + len(self.text)

    @property
    def blank(self) -> bool:
        return not self.text.strip()


@dataclass(frozen=True)
class SourceDocument:
    document_id: object
    document_sha256: str
    text: str  # 페이지 text를 순서대로 이은 원문
    lines: tuple[Line, ...]
    page_starts: tuple[int, ...]  # page_starts[i] = (i+1)쪽이 시작하는 위치
    furniture: frozenset[int]  # 반복 머리글·바닥글 줄의 start (구조 처리용)

    def index_text(self, start: int, end: int) -> str:
        """[start, end) 원문에서 식별 정보 없는 고정 문구 머리글·바닥글 줄만 뺀 색인용 텍스트."""
        out, pos = [], start
        for line in self.lines:
            if (
                line.start in self.furniture
                and BOILERPLATE.match(line.text)
                and line.end > start
                and line.start < end
            ):
                out.append(self.text[pos:max(pos, line.start)])
                pos = max(pos, min(line.end, end))
        out.append(self.text[pos:end])
        return "".join(out)

    def pages_of(self, start: int, end: int) -> tuple[int, int]:
        """[start, end) 구간 중 공백이 아닌 글자가 있는 첫·마지막 페이지."""
        span = self.text[start:end]
        first = start + (len(span) - len(span.lstrip()))
        last = start + len(span.rstrip()) - 1
        return self._page_at(first), self._page_at(last)

    def _page_at(self, pos: int) -> int:
        page = 1
        for i, s in enumerate(self.page_starts, start=1):
            if s <= pos:
                page = i
        return page


def load(pages: Sequence[ParsedPageLike]) -> SourceDocument:
    if not pages:
        raise ChunkingError("페이지가 없습니다")
    first = pages[0].document
    for p in pages:
        if (p.document.document_id, p.document.sha256) != (first.document_id, first.sha256):
            raise ChunkingError("다른 문서(또는 다른 해시)의 페이지가 섞여 있습니다")
    if [p.page for p in pages] != list(range(1, len(pages) + 1)):
        raise ChunkingError(f"페이지 번호가 1부터 연속이 아닙니다: {[p.page for p in pages]}")
    if not first.sha256:
        raise ChunkingError("DocRef에 sha256이 없습니다")

    lines, page_starts, pos = [], [], 0
    for p in pages:
        page_starts.append(pos)
        for raw in p.text.splitlines(keepends=True):  # 페이지별로 나눠 줄이 페이지를 넘지 않게 함
            lines.append(Line(p.page, pos, raw))
            pos += len(raw)
    text = "".join(p.text for p in pages)
    assert pos == len(text)
    return SourceDocument(first.document_id, first.sha256, text, tuple(lines), tuple(page_starts), _furniture(lines))


def _furniture(lines: list[Line]) -> frozenset[int]:
    found = set()
    by_page: dict[int, list[Line]] = {}
    for line in lines:
        if not line.blank:
            by_page.setdefault(line.page, []).append(line)
    for page_lines in by_page.values():
        if PAGE_HEADER.match(page_lines[0].text):
            found.add(page_lines[0].start)
        if len(page_lines) > 1 and PAGE_FOOTER.match(page_lines[-1].text):
            found.add(page_lines[-1].start)
    return frozenset(found)


def non_ws_len(text: str) -> int:
    return len(re.sub(r"\s", "", text))


def to_chunks(doc: SourceDocument, spans: list[tuple[int, int, str | None]], version: str) -> list[Chunk]:
    """원문을 빈틈·겹침 없이 나눈 구간 → Chunk. 공백만 있는 구간은 앞 구간에 붙입니다(맨 앞이면 뒤 구간에)."""
    assert spans and spans[0][0] == 0 and spans[-1][1] == len(doc.text)
    assert all(a[1] == b[0] for a, b in zip(spans, spans[1:])), "구간 사이에 빈틈이나 겹침이 있습니다"
    merged: list[list] = []
    pending_start = None
    for start, end, path in spans:
        if not doc.text[start:end].strip():
            if merged:
                merged[-1][1] = end
            elif pending_start is None:
                pending_start = start
            continue
        if pending_start is not None:
            start, pending_start = pending_start, None
        merged.append([start, end, path])
    if not merged:  # 문서 전체가 공백
        return []
    chunks = []
    for i, (start, end, path) in enumerate(merged):
        page_start, page_end = doc.pages_of(start, end)
        chunks.append(Chunk(
            document_id=doc.document_id, document_sha256=doc.document_sha256, chunk_index=i,
            page_start=page_start, page_end=page_end, section_path=path,
            text=doc.text[start:end], index_text=doc.index_text(start, end),
            chunker_version=version, char_start=start, char_end=end,
        ))  # fmt: skip
    return chunks
