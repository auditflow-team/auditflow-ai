"""Fixed-size Chunking — 비교 실험용 기준선.

문서 원문(페이지 text를 이은 문자열)을 글자 수로만 자릅니다. 제목·문단·표·줄 경계를 보지 않으며,
겹침(overlap)도 두지 않아 청크 text를 이으면 원문과 같습니다.
고정 문구만 담아 index_text가 비는 조각은 이웃 청크에 합칩니다 (이때 size를 초과할 수 있음).
"""

from __future__ import annotations

from collections.abc import Sequence

from chunker.document import ChunkingError, load, to_chunks
from chunker.models import Chunk, ParsedPageLike

# 공백 포함 글자 수. Structure-aware(max_chars=800) 청크의 평균 길이(공백 포함 약 460자, 더미 109건)와
# 비슷하게 맞춰 청크 수가 비슷한 조건에서 비교합니다.
DEFAULT_SIZE = 500


def fixed_size_chunks(pages: Sequence[ParsedPageLike], size: int = DEFAULT_SIZE) -> list[Chunk]:
    if size <= 0:
        raise ChunkingError("size는 1 이상이어야 합니다")
    doc = load(pages)
    spans = [(i, min(i + size, len(doc.text)), None) for i in range(0, len(doc.text), size)]
    if not spans:
        return []
    # 바닥글 일부만 남은 마지막 조각 등은 검색할 내용이 없습니다.
    # 원문을 버리거나 제거 정책을 바꾸지 않고 이웃 구간에 붙입니다.
    merged: list[tuple[int, int, None]] = []
    for start, end, _ in spans:
        if merged and (
            not doc.index_text(start, end).strip()
            or not doc.index_text(merged[-1][0], merged[-1][1]).strip()
        ):
            merged[-1] = (merged[-1][0], end, None)
        else:
            merged.append((start, end, None))
    return to_chunks(doc, merged, f"fixed-v1-{size}")
