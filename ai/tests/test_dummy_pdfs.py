"""더미 PDF 109건으로 파서를 확인합니다 (backend/dummy_data)."""

import hashlib

import pymupdf
import pytest

from pdf_parser import DocRef, JsonDirPageStore, PdfPageService


@pytest.fixture(scope="module")
def parsed_all(dummy_documents, tmp_path_factory):
    """109건을 JSON 저장소에 파싱해 두고, 새 서비스 인스턴스로 다시 엽니다 (저장 후 재조회)."""
    store_dir = tmp_path_factory.mktemp("parsed_pages")
    writer = PdfPageService(JsonDirPageStore(store_dir))
    for doc_id, version, path in dummy_documents.values():
        writer.parse_document(path, doc_id, version)
    return PdfPageService(JsonDirPageStore(store_dir))


def _ref(dummy_documents, key) -> DocRef:
    doc_id, version, path = dummy_documents[key]
    return DocRef(doc_id, version, hashlib.sha256(path.read_bytes()).hexdigest())


def test_all_109_pdfs_parse_with_every_page(dummy_documents, parsed_all):
    total = 0
    for key, (_, _, path) in dummy_documents.items():
        pages = parsed_all.get_document_pages(_ref(dummy_documents, key))
        with pymupdf.open(path) as doc:
            assert [p.page for p in pages] == list(range(1, doc.page_count + 1)), key
        assert all(p.text.strip() for p in pages), f"{key}: 빈 페이지가 있습니다"
        total += len(pages)

    assert len(dummy_documents) == 109
    assert total == 451  # SOP 등 4쪽 × 94건 + 변경관리 5쪽 × 15건


def test_real_table_rows_keep_cell_order(dummy_documents, parsed_all):
    # DOC-058 p2 §4: Stability 결과표 (조건·주차 | 시료 ID | pH | 함량 % / 수분 %)
    p2 = parsed_all.get_document_pages(_ref(dummy_documents, "DOC-058"))[1].text
    row = next(line for line in p2.splitlines() if "LT-2507-T04" in line)
    assert row.split() == ["장기", "4주", "LT-2507-T04", "6.3", "99.7", "/", "1.6"]

    # DOC-036 p1 메타데이터 표: 화면에서 잘 안 보이는 머리글 행도 텍스트로 남음
    p1 = parsed_all.get_document_pages(_ref(dummy_documents, "DOC-036"))[0].text
    assert "관리 항목" in p1 and "CHG-2507" in p1 and "L-2507" in p1


def test_parsed_hash_matches_file(dummy_documents, parsed_all):
    for key in ("DOC-001", "DOC-058", "DOC-078", "DOC-109"):
        ref = _ref(dummy_documents, key)
        pages = parsed_all.get_document_pages(ref)
        assert {p.document.sha256 for p in pages} == {ref.sha256}
