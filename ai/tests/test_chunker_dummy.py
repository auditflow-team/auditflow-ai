"""더미 PDF 109건을 파서 → 청커로 실제 처리해 봅니다. (Gold Set은 쓰지 않음)"""

import hashlib
import json
import math
import re
import statistics
import uuid
from collections import Counter

import pytest

from chunker import fixed_size_chunks, heading_of, structure_chunks
from chunker.document import load, non_ws_len
from chunker.structure import COLUMN_GAP, DEFAULT_MAX_CHARS
from pdf_parser import DocRef, InMemoryPageStore, ParsedPage, PdfPageService


@pytest.fixture(scope="module")
def all_pages(dummy_documents):
    """parse_document → get_document_pages (실제 파서 경로)로 받은 페이지."""
    service = PdfPageService(InMemoryPageStore())
    out = {}
    for key, (doc_id, version, path) in dummy_documents.items():
        service.parse_document(path, doc_id, version)
        out[key] = service.get_document_pages(DocRef(doc_id, version, hashlib.sha256(path.read_bytes()).hexdigest()))
    return out


@pytest.fixture(scope="module")
def structured(all_pages):
    return {key: structure_chunks(pages) for key, pages in all_pages.items()}


def _exact_pages(pages, chunk):
    # 청커의 조회 함수를 재사용하지 않고 페이지 원문의 실제 겹치는 구간으로 확인합니다.
    covered, offset = [], 0
    for page in pages:
        start = max(chunk.char_start, offset)
        end = min(chunk.char_end, offset + len(page.text))
        if start < end and page.text[start - offset:end - offset].strip():
            covered.append(page.page)
        offset += len(page.text)
    return min(covered), max(covered)


@pytest.mark.parametrize("chunker", [structure_chunks, fixed_size_chunks])
def test_all_109_documents_chunk_without_loss(all_pages, chunker):
    assert len(all_pages) == 109
    for key, pages in all_pages.items():
        chunks = chunker(pages)
        doc = load(pages)
        assert chunks, key
        assert "".join(c.text for c in chunks) == doc.text, f"{key}: 원문 누락·중복·순서 변경"
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
        assert chunks[0].char_start == 0 and chunks[-1].char_end == len(doc.text)
        assert all(a.char_end == b.char_start for a, b in zip(chunks, chunks[1:]))
        assert all(c.text == doc.text[c.char_start:c.char_end] for c in chunks), key
        assert all(_exact_pages(pages, c) == (c.page_start, c.page_end) for c in chunks), key
        assert {(c.document_id, c.document_sha256) for c in chunks} == {(pages[0].document.document_id, pages[0].document.sha256)}


# 문서ID·문서번호·버전·제품·Lot·변경번호 같은 검색 식별자
IDENTIFIER = re.compile(
    r"DOC-\d{3}|\b(?:SOP|CHG|VR|VP|STB|DEV|CAPA|MBR|QI|RM|EQ|TRN|LOG|SAMPLE|EMAIL|RECON)-[\w-]+|\bv\d+\.\d+|\bP-0\d\b|\bL-\d{4}\b"
)


# 구현의 furniture/BOILERPLATE를 사용하지 않는 독립적인 삭제 허용 목록.
# 페이지의 온전한 첫/마지막 비공백 줄을 검사한 뒤 문서 좌표로 검증합니다.
ALLOWED_HEADER = re.compile(r"AUDITFLOW AI\s+\|\s+SYNTHETIC QUALITY RECORD")
ALLOWED_FOOTER = re.compile(
    r"(?:합성 예시 (?:데이터|문서)\s*[·|]\s*)?SIMULATION / NOT FOR REGULATORY USE\s*\d*"
)


def _retained_positions(pages):
    source = "".join(p.text for p in pages)
    retained = bytearray([1]) * len(source)
    offset = 0
    for page in pages:
        lines = page.text.splitlines(keepends=True)
        nonblank = [i for i, line in enumerate(lines) if line.strip()]
        for i, line in enumerate(lines):
            allowed = nonblank and (
                (i == nonblank[0] and ALLOWED_HEADER.fullmatch(line.strip()))
                or (len(nonblank) > 1 and i == nonblank[-1] and ALLOWED_FOOTER.fullmatch(line.strip()))
            )
            if allowed:
                retained[offset:offset + len(line)] = bytes(len(line))
            offset += len(line)
    assert offset == len(source)
    return source, retained


def _assert_index_text(pages, chunks):
    source, retained = _retained_positions(pages)
    for chunk in chunks:
        expected = "".join(source[i] for i in range(chunk.char_start, chunk.char_end) if retained[i])
        assert chunk.index_text == expected, f"chunk {chunk.chunk_index}: 허용 구간 이외의 삭제·추가·변경"
        # set이 아니라 중복 식별자의 출현 횟수도 보존해야 합니다.
        assert Counter(IDENTIFIER.findall(chunk.text)) == Counter(IDENTIFIER.findall(chunk.index_text)), (
            f"chunk {chunk.chunk_index}: 식별자 출현 횟수가 달라짐"
        )
    # Fixed-size 경계에서 잘린 식별자도 원문 좌표의 모든 글자가 남아야 합니다.
    for match in IDENTIFIER.finditer(source):
        assert all(retained[match.start():match.end()]), match.group()
    return retained.count(0)


@pytest.mark.parametrize("chunker", [structure_chunks, fixed_size_chunks])
def test_index_text_keeps_every_identifier_and_drops_only_boilerplate(all_pages, chunker):
    removed_total = 0
    for key, pages in all_pages.items():
        chunks = chunker(pages)
        removed_total += _assert_index_text(pages, chunks)
        assert all(c.index_text.strip() for c in chunks), f"{key}: 색인할 내용이 없음"
    assert removed_total > 0


@pytest.mark.parametrize("chunker", [structure_chunks, fixed_size_chunks])
def test_index_text_with_no_newline_between_pages_and_split_footer(chunker):
    ref = DocRef(uuid.UUID(int=1), "v1.0", "a" * 64)
    footer = "합성 예시 문서 | SIMULATION / NOT FOR REGULATORY USE 1"
    # fixed-size의 500자 경계를 footer 중간에 배치합니다.
    prefix = "1. 목적\n\nDOC-900 SOP-1 v1.0 P-01 L-2507 CHG-2507\n"
    body = prefix + "가" * (500 - len(prefix) - footer.index("REGULATORY") - 1) + "\n"
    texts = [body + footer,
             "AUDITFLOW AI  |  SYNTHETIC QUALITY RECORD\n\n"
             "DOC-900 SOP-1 v1.0 P-01 L-2507 CHG-2507\n\n"
             "SIMULATION / NOT FOR REGULATORY USE\n\n본문 마지막 문장.\n"]
    pages = [ParsedPage(ref, i, text, "test") for i, text in enumerate(texts, 1)]
    chunks = chunker(pages)
    assert "".join(c.text for c in chunks) == "".join(texts)
    _assert_index_text(pages, chunks)
    assert "".join(c.index_text for c in chunks) == body + texts[1].split("\n", 1)[1]
    assert "SIMULATION / NOT FOR REGULATORY USE" in chunks[-1].index_text


def test_index_text_oracle_rejects_identifier_or_body_loss():
    from dataclasses import replace

    ref = DocRef(uuid.UUID(int=1), "v1.0", "a" * 64)
    pages = [ParsedPage(ref, 1, "DOC-900 | SOP-1 | v1.0\n\n1. 목적\n\n본문 P-01 P-01\n", "test")]
    chunks = structure_chunks(pages)
    for removed in ("DOC-900 | SOP-1 | v1.0\n", "P-01", "본문"):
        broken = [replace(c, index_text=c.index_text.replace(removed, "", 1)) for c in chunks]
        with pytest.raises(AssertionError):
            _assert_index_text(pages, broken)


@pytest.mark.parametrize("chunker", [structure_chunks, fixed_size_chunks])
def test_chunking_measurements(all_pages, chunker):
    chunks = [c for pages in all_pages.values() for c in chunker(pages)]

    def distribution(values):
        values = sorted(values)
        return {"min": values[0], "mean": round(statistics.mean(values), 2),
                "p50": statistics.median(values), "p95": values[math.ceil(len(values) * .95) - 1],
                "max": values[-1]}

    missing = sum(bool(Counter(IDENTIFIER.findall(c.text)) - Counter(IDENTIFIER.findall(c.index_text))) for c in chunks)
    removed = sum(len(c.text) - len(c.index_text) for c in chunks)
    cut_lines = cut_table_rows = headers = footers = 0
    for pages in all_pages.values():
        boundaries = {c.char_start for c in chunker(pages)}
        offset = 0
        for page in pages:
            nonblank = [line for line in page.text.splitlines() if line.strip()]
            if nonblank:
                headers += bool(ALLOWED_HEADER.fullmatch(nonblank[0].strip()))
                footers += len(nonblank) > 1 and bool(ALLOWED_FOOTER.fullmatch(nonblank[-1].strip()))
            for line in page.text.splitlines(keepends=True):
                cut = any(offset < start < offset + len(line) for start in boundaries)
                cut_lines += cut
                cut_table_rows += cut and bool(COLUMN_GAP.search(line.strip()))
                offset += len(line)
    if chunker is structure_chunks:
        assert cut_lines == cut_table_rows == 0
    assert all(c.index_text.strip() for c in chunks)
    assert missing == 0
    assert removed == sum(_assert_index_text(pages, chunker(pages)) for pages in all_pages.values())
    print(json.dumps({"chunker": chunker.__name__, "documents": len(all_pages),
                      "pages": sum(map(len, all_pages.values())), "chunks": len(chunks),
                      "text_chars": distribution([len(c.text) for c in chunks]),
                      "non_ws_chars": distribution([non_ws_len(c.text) for c in chunks]),
                      "index_chars": distribution([len(c.index_text) for c in chunks]),
                      "allowed_header_lines": headers, "allowed_footer_lines": footers,
                      "cut_lines": cut_lines, "cut_table_rows": cut_table_rows,
                      "oversize_non_ws_800": sum(non_ws_len(c.text) > 800 for c in chunks),
                      "identifier_missing_chunks": missing, "removed_chars": removed}, sort_keys=True))


def test_section_boundaries_are_preserved(all_pages, structured):
    """제목 줄 앞에 같은 청크의 본문이 오지 않음 (앞에 올 수 있는 것은 본문 없는 상위 제목뿐)."""
    headings = 0
    for key, chunks in structured.items():
        doc = load(all_pages[key])
        for chunk in chunks:
            before_heading = []
            for line in doc.lines:
                if not (chunk.char_start <= line.start < chunk.char_end) or line.blank or line.start in doc.furniture:
                    continue
                if heading_of(line.text):
                    headings += 1
                    assert all(heading_of(t) for t in before_heading), f"{key} {chunk.section_path}: 본문 뒤에 제목"
                before_heading.append(line.text)
    assert headings == 1326  # PyMuPDF 추출 기준 H1 1025 + H2 301


def test_structure_chunks_never_cut_inside_a_line(all_pages, structured):
    for key, chunks in structured.items():
        doc = load(all_pages[key])
        starts = {c.char_start for c in chunks}
        assert all(line.start in starts or not any(line.start < s < line.end for s in starts) for line in doc.lines), key


def test_section_path_is_set_except_document_preamble(structured):
    for key, chunks in structured.items():
        assert chunks[0].section_path is None or chunks[0].section_path[0].isdigit(), key
        assert all(c.section_path for c in chunks[1:]), key


def test_chunk_size_distribution(structured):
    sizes = sorted(non_ws_len(c.text) for chunks in structured.values() for c in chunks)
    oversize = [s for s in sizes if s > DEFAULT_MAX_CHARS]

    assert 1000 <= len(sizes) <= 2000
    assert sizes[0] >= 40, "제목만 있는 청크 같은 지나치게 작은 청크가 있습니다"
    assert len(oversize) <= len(sizes) * 0.01  # 문단·제목 묶음이 목표 길이를 넘는 경우만


def test_fixed_size_baseline_cuts_lines_and_table_rows(all_pages):
    """기준선과의 차이를 수치로 남김: Fixed-size는 줄·표 행 중간에서 자릅니다."""
    cut_rows = 0
    for pages in all_pages.values():
        doc = load(pages)
        starts = {c.char_start for c in fixed_size_chunks(pages)}
        cut_rows += sum(
            1 for line in doc.lines if any(line.start < s < line.end for s in starts) and COLUMN_GAP.search(line.text.strip())
        )
    assert cut_rows > 0
