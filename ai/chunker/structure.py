"""Structure-aware Chunking — 절 제목·표·문단 경계를 지키며 자릅니다.

규칙은 더미 PDF 109건(PyMuPDF 추출, 2026-11-05)을 분석해 정했습니다.
- 절 제목: `N. 제목`(H1)과 `N.M 제목`(H2). 제목은 40자 이하, 글자로 시작, 열 간격 없음, "다."로 끝나지 않음.
  번호가 붙은 표 행(예: `1. 발견·보고   시각, 위치 …`)은 열 간격이 있어 제목으로 보지 않습니다.
- 블록: 빈 줄로 나뉜 줄 묶음 (PyMuPDF 출력에서 문단 하나 또는 표 한 행).
- 표 블록: 두 칸 이상 공백으로 나뉜 열이 있는 줄을 포함. 이어진 표 블록은 하나의 표 묶음으로 다룹니다.
- 번호 항목 `1)`·`2)`는 문단 안에 이어 쓰여 있어 문단과 함께 둡니다 (줄 단위 경계가 아님).

자르는 방법
- 새 절 제목에서 항상 새 청크를 시작합니다. 제목은 바로 뒤 내용과 같은 청크에 둡니다.
- 절이 max_chars(공백 제외 글자 수)를 넘으면 블록 경계에서 나눕니다. 표 묶음은 통째로 두고,
  표 하나가 max_chars보다 크면 **행(블록) 경계에서만** 나눕니다. 문단 하나가 max_chars보다 커도 자르지 않습니다.
- 원문을 고치거나 다시 쓰지 않습니다. 청크 text를 이으면 원문과 같습니다.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from chunker.document import ChunkingError, Line, SourceDocument, load, non_ws_len, to_chunks
from chunker.models import Chunk, ParsedPageLike

DEFAULT_MAX_CHARS = 800  # 공백 제외 글자 수

H2 = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\s+([가-힣A-Za-z].*?)\s*$")
H1 = re.compile(r"^\s*(\d{1,2})\.\s+([가-힣A-Za-z].*?)\s*$")
COLUMN_GAP = re.compile(r"\S\s{2,}\S")
MAX_TITLE = 40


def heading_of(line: str) -> tuple[int, str] | None:
    """제목 줄이면 (단계, 제목), 아니면 None. 단계 1 = `N.`, 2 = `N.M`."""
    if COLUMN_GAP.search(line.strip()):
        return None
    for level, pattern in ((2, H2), (1, H1)):
        m = pattern.match(line)
        if m:
            title = m.group(m.lastindex)
            if len(title) <= MAX_TITLE and not title.endswith("다."):
                return level, re.sub(r"\s+", " ", line.strip())
    return None


@dataclass
class Block:
    lines: list[Line]
    kind: str  # "heading" | "table" | "text" | "furniture"

    @property
    def start(self) -> int:
        return self.lines[0].start

    @property
    def end(self) -> int:
        return self.lines[-1].end

    @property
    def size(self) -> int:
        return 0 if self.kind == "furniture" else non_ws_len("".join(line.text for line in self.lines))


def _blocks(doc: SourceDocument) -> list[Block]:
    blocks: list[Block] = []
    current: list[Line] = []

    def close():
        if current:
            content = [ln for ln in current if not ln.blank]
            if all(ln.start in doc.furniture for ln in content):
                kind = "furniture"
            elif any(COLUMN_GAP.search(ln.text.strip()) for ln in content if ln.start not in doc.furniture):
                kind = "table"
            else:
                kind = "text"
            blocks.append(Block(list(current), kind))
            current.clear()

    for line in doc.lines:
        if not line.blank and line.start not in doc.furniture and heading_of(line.text):
            close()
            blocks.append(Block([line], "heading"))
            continue
        if current and not line.blank and current[-1].blank:
            close()  # 빈 줄 다음의 새 내용 → 새 블록 (빈 줄은 앞 블록 끝에 붙음)
        current.append(line)
    close()
    # 제목 뒤 빈 줄은 다음 블록 앞에 따로 남지 않게 제목 블록에 붙임
    merged: list[Block] = []
    for b in blocks:
        if merged and merged[-1].kind == "heading" and all(ln.blank for ln in b.lines):
            merged[-1].lines.extend(b.lines)
        else:
            merged.append(b)
    return merged


def _sections(blocks: list[Block]) -> list[tuple[str | None, list[Block]]]:
    sections: list[tuple[str | None, list[Block]]] = [(None, [])]
    h1: str | None = None
    for b in blocks:
        if b.kind == "heading":
            level, title = heading_of(b.lines[0].text)
            if level == 1:
                h1, path = title, title
            else:
                path = f"{h1} > {title}" if h1 else title
            sections.append((path, [b]))
        else:
            sections[-1][1].append(b)
    # 본문 없이 제목·머리글·바닥글만 있는 절(예: `4. 조사 및 원인 평가` 바로 뒤에 `4.1 …`, 머리글뿐인 머리말)은
    # 다음 절 앞에 붙여 제목만 있거나 색인할 내용이 없는 청크가 생기지 않게 함. 경로는 다음 절 것을 씀
    out: list[tuple[str | None, list[Block]]] = []
    carry: list[Block] = []
    for path, bs in sections:
        if not bs:
            continue
        if carry:
            bs, carry = carry + bs, []
        if all(b.kind in ("heading", "furniture") for b in bs):
            carry = bs
            continue
        out.append((path, bs))
    if carry:  # 문서 끝의 제목만 있는 절은 그대로 둠
        out.append((sections[-1][0], carry))
    return out


def _units(blocks: list[Block]) -> list[list[Block]]:
    """나누지 않을 단위: 제목은 뒤 단위에 붙이고, 이어진 표 블록(사이의 머리글·바닥글 포함)은 한 단위."""
    units: list[list[Block]] = []
    for b in blocks:
        prev = units[-1] if units else None
        if prev and prev[-1].kind == "heading":
            prev.append(b)
        elif prev and b.kind == "table" and _is_table_unit(prev):
            prev.append(b)
        elif prev and b.kind == "furniture":
            prev.append(b)  # 페이지 경계의 머리글·바닥글은 앞 단위에 붙음 (크기 0)
        else:
            units.append([b])
    return units


def _is_table_unit(unit: list[Block]) -> bool:
    kinds = [b.kind for b in unit if b.kind != "furniture"]
    return bool(kinds) and kinds[-1] == "table"


def _pack(units: list[list[Block]], max_chars: int) -> list[list[Block]]:
    chunks: list[list[Block]] = []
    current: list[Block] = []
    size = 0
    for unit in units:
        unit_size = sum(b.size for b in unit)
        if unit_size > max_chars and _is_table_unit(unit):
            # 큰 표: 행(블록) 경계에서만 나눔. 표 앞 제목·문단은 첫 조각에 남음
            for b in unit:
                if current and size + b.size > max_chars and b.size:
                    chunks.append(current)
                    current, size = [], 0
                current.append(b)
                size += b.size
            continue
        if current and size + unit_size > max_chars:
            chunks.append(current)
            current, size = [], 0
        current.extend(unit)
        size += unit_size
    if current:
        chunks.append(current)
    return chunks


def structure_chunks(pages: Sequence[ParsedPageLike], max_chars: int = DEFAULT_MAX_CHARS) -> list[Chunk]:
    if max_chars <= 0:
        raise ChunkingError("max_chars는 1 이상이어야 합니다")
    doc = load(pages)
    if not doc.text:
        return []
    spans: list[tuple[int, int, str | None]] = []
    for path, blocks in _sections(_blocks(doc)):
        for group in _pack(_units(blocks), max_chars):
            spans.append((group[0].start, group[-1].end, path))
    return to_chunks(doc, spans, f"structure-v1-{max_chars}")
