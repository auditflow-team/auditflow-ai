"""청커 단위 테스트 (페이지 텍스트를 직접 만들어 규칙별로 확인)."""

import uuid

import pytest

from chunker import ChunkingError, fixed_size_chunks, structure_chunks
from pdf_parser import DocRef, ParsedPage

REF = DocRef(uuid.UUID("00000000-0000-4000-8000-00000000c001"), "v1.0", "a" * 64)


def pages_of(*texts, ref=REF):
    return [ParsedPage(ref, i, t, "test") for i, t in enumerate(texts, start=1)]


def joined(chunks):
    return "".join(c.text for c in chunks)


SOP_PAGE_1 = (
    "DOC-900 | SOP-1 | v1.0\n\n"
    "표준작업절차서\n\n"
    "관리 항목     기록 내용        관리 항목     기록 내용\n\n"
    "1. 목적\n\n"
    "목적 문장이다. 승인된 조건에서만 적용한다.\n\n"
    "2. 절차\n\n"
    "2.1 수행 전 확인\n\n"
    "수행 전에 대상과 개정을 확인한다.\n\n"
    "SIMULATION / NOT FOR REGULATORY USE 1\n"
)
SOP_PAGE_2 = (
    "DOC-900 | SOP-1 | v1.0\n\n"
    "수행 전 확인이 이어지는 문단이다.\n\n"
    "2.2 실행 및 검토\n\n"
    "판단 항목     필수 근거      처리 원칙\n\n"
    "대상 식별     문서번호       불일치는 보류\n\n"
    "SIMULATION / NOT FOR REGULATORY USE 2\n"
)


@pytest.mark.parametrize("chunker", [structure_chunks, fixed_size_chunks])
def test_chunks_rebuild_the_original_in_order(chunker):
    pages = pages_of(SOP_PAGE_1, SOP_PAGE_2)
    chunks = chunker(pages)

    assert joined(chunks) == SOP_PAGE_1 + SOP_PAGE_2  # 누락·중복·순서 변경 없음
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(a.char_end == b.char_start for a, b in zip(chunks, chunks[1:]))
    assert all(c.text.strip() for c in chunks)
    assert {(c.document_id, c.document_sha256) for c in chunks} == {(REF.document_id, REF.sha256)}


def test_each_section_starts_a_chunk_with_its_heading():
    chunks = structure_chunks(pages_of(SOP_PAGE_1, SOP_PAGE_2))

    paths = [c.section_path for c in chunks]
    assert paths == [None, "1. 목적", "2. 절차 > 2.1 수행 전 확인", "2. 절차 > 2.2 실행 및 검토"]
    assert chunks[1].text.startswith("1. 목적") and "목적 문장이다" in chunks[1].text
    # 본문이 없는 상위 절(2. 절차)은 하위 절 청크 앞에 붙고, 제목만 있는 청크는 없음
    assert chunks[2].text.startswith("2. 절차\n\n2.1 수행 전 확인")
    # 페이지를 넘는 절: 2.1은 1쪽에서 시작해 2쪽 문단까지
    assert (chunks[2].page_start, chunks[2].page_end) == (1, 2)
    assert "이어지는 문단" in chunks[2].text


def test_numbered_table_rows_are_not_headings():
    text = (
        "3. 사건 사실과 초기 조치\n\n"
        "단계          기록할 사실            확인 근거\n\n"
        "1. 발견·보고  시각, 위치, 보고 역할   원본 기록의 작성 시각\n\n"
        "2. 현장 통제  중지·격리 대상         보류 라벨, 위치 이력\n"
    )
    chunks = structure_chunks(pages_of(text))

    assert [c.section_path for c in chunks] == ["3. 사건 사실과 초기 조치"]


def test_sentence_starting_with_a_number_is_not_a_heading():
    text = "1. 목적\n\n2. 이 문장은 번호로 시작하지만 제목이 아니라 문장이므로 다음 절을 만들지 않는다.\n"
    assert [c.section_path for c in structure_chunks(pages_of(text))] == ["1. 목적"]


def test_table_stays_whole_when_it_fits():
    rows = "".join(f"항목{n}       기준{n}        결과{n}\n\n" for n in range(10))
    chunks = structure_chunks(pages_of("4. 세부 검토 항목\n\n" + rows), max_chars=800)

    assert len(chunks) == 1 and chunks[0].text.endswith(rows)


def test_long_table_is_split_only_between_rows():
    rows = [f"항목{n:02d}       기준값{n:02d}이상        결과{n:02d}적합\n\n" for n in range(40)]
    text = "4. 세부 검토 항목\n\n" + "".join(rows)
    chunks = structure_chunks(pages_of(text), max_chars=200)

    assert len(chunks) > 1
    assert joined(chunks) == text
    assert {c.section_path for c in chunks} == {"4. 세부 검토 항목"}
    row_set = set(rows)
    for c in chunks:
        body = c.text.removeprefix("4. 세부 검토 항목\n\n")
        pieces = [r + "\n\n" for r in body.split("\n\n") if r]
        assert all(p in row_set for p in pieces), "표 행이 중간에서 잘렸습니다"


def test_long_paragraph_is_not_split():
    paragraph = "긴 문단이다. " * 200 + "\n"
    chunks = structure_chunks(pages_of("5. 결과\n\n" + paragraph), max_chars=100)

    assert len(chunks) == 1  # 문단 안에서는 자르지 않음 (max_chars를 넘을 수 있음)


def test_index_text_drops_only_boilerplate_footer_and_keeps_identifying_header():
    chunks = structure_chunks(pages_of(SOP_PAGE_1, SOP_PAGE_2))
    crossing = chunks[2]

    assert "DOC-900 | SOP-1 | v1.0" in crossing.text  # 원문은 그대로
    assert "SIMULATION / NOT FOR REGULATORY USE 1" in crossing.text
    # 문서번호·버전이 든 머리글은 그 페이지 청크의 식별자라 색인에도 남김
    assert "DOC-900 | SOP-1 | v1.0" in crossing.index_text
    assert "SIMULATION / NOT FOR REGULATORY USE" not in crossing.index_text
    assert "이어지는 문단" in crossing.index_text


def test_identifying_footer_is_kept_and_spaced_boilerplate_header_is_dropped():
    page_1 = "AUDITFLOW AI  |  SYNTHETIC QUALITY RECORD\n\n1. 목적\n\n첫 쪽 문장이다.\n\nCHG-2507 | SIMULATION / NOT FOR REGULATORY USE | 1\n"
    page_2 = "AUDITFLOW AI  | SYNTHETIC QUALITY RECORD\n\n둘째 쪽 문장이다.\n\n합성 예시 데이터 · SIMULATION / NOT FOR REGULATORY USE 2\n"
    chunks = structure_chunks(pages_of(page_1, page_2))
    chunk = chunks[0]

    assert len(chunks) == 1  # 머리글뿐인 머리말은 따로 청크가 되지 않고 다음 절에 붙음
    assert chunk.section_path == "1. 목적"
    assert "AUDITFLOW" not in chunk.index_text  # 공백 수가 달라도 고정 문구는 제거
    assert "합성 예시 데이터" not in chunk.index_text
    assert "CHG-2507 | SIMULATION / NOT FOR REGULATORY USE | 1" in chunk.index_text  # 변경번호가 든 바닥글은 남김
    assert "둘째 쪽 문장이다" in chunk.index_text


def test_footer_text_inside_body_is_kept_in_index_text():
    text = "1. 목적\n\n근거 자료       SIMULATION / NOT FOR REGULATORY USE\n\n본문 마지막 문장이다.\n"
    chunk = structure_chunks(pages_of(text))[0]

    assert "근거 자료       SIMULATION / NOT FOR REGULATORY USE" in chunk.index_text


def test_blank_page_in_the_middle_is_skipped_in_page_range():
    chunks = structure_chunks(pages_of("1. 목적\n\n첫 쪽 문장이다.\n", "", "셋째 쪽 문장이다.\n"))

    assert joined(chunks) == "1. 목적\n\n첫 쪽 문장이다.\n셋째 쪽 문장이다.\n"
    assert (chunks[-1].page_start, chunks[-1].page_end) == (1, 3)


@pytest.mark.parametrize("chunker", [structure_chunks, fixed_size_chunks])
def test_whitespace_only_document_has_no_chunks(chunker):
    assert chunker(pages_of("", "  \n\n")) == []


@pytest.mark.parametrize("chunker", [structure_chunks, fixed_size_chunks])
def test_invalid_input_raises(chunker):
    with pytest.raises(ChunkingError):
        chunker([])
    other = DocRef(uuid.uuid4(), "v1.0", "b" * 64)
    with pytest.raises(ChunkingError):
        chunker([ParsedPage(REF, 1, "a\n", "t"), ParsedPage(other, 2, "b\n", "t")])
    with pytest.raises(ChunkingError):
        chunker([ParsedPage(REF, 1, "a\n", "t"), ParsedPage(REF, 3, "b\n", "t")])


def test_fixed_size_cuts_by_length_only():
    text = "가나다라마바사아자차\n" * 30
    chunks = fixed_size_chunks(pages_of(text), size=50)

    assert joined(chunks) == text
    assert all(len(c.text) <= 50 for c in chunks)
    assert {c.section_path for c in chunks} == {None}
    with pytest.raises(ChunkingError):
        fixed_size_chunks(pages_of(text), size=0)


def test_chunker_version_fits_db_column():
    pages = pages_of(SOP_PAGE_1)
    for chunk in structure_chunks(pages) + fixed_size_chunks(pages):
        assert len(chunk.chunker_version) <= 32  # document_chunks.chunker_version VARCHAR(32)


@pytest.mark.parametrize("placement", ["prefix", "suffix"])
def test_fixed_size_merges_boilerplate_only_span_without_losing_source(placement):
    size = 60
    body = "1. 목적\n\nP-01 L-2507 CHG-2507 본문\n"
    if placement == "prefix":
        header = "AUDITFLOW AI  |  SYNTHETIC QUALITY RECORD\n"
        furniture = header + "\n" * (size - len(header))
        text = furniture + body
        expected_index = furniture[len(header):] + body
    else:
        body += "가" * (size - len(body) - 1) + "\n"
        furniture = "SIMULATION / NOT FOR REGULATORY USE 1"
        text = body + furniture
        expected_index = body
    chunks = fixed_size_chunks(pages_of(text), size=size)

    assert len(chunks) == 1
    assert chunks[0].text == text
    assert chunks[0].index_text == expected_index
    assert len(chunks[0].text) > size  # 원문 보존을 위한 명시적인 예외


def test_fixed_size_keeps_source_even_when_document_is_only_boilerplate():
    text = "AUDITFLOW AI | SYNTHETIC QUALITY RECORD\n"
    chunks = fixed_size_chunks(pages_of(text), size=10)

    assert joined(chunks) == text
    assert len(chunks) == 1
    assert chunks[0].index_text == ""  # 검색 본문 자체가 없는 입력
