"""PDF 파서 단위 테스트 (합성 PDF). contracts §5-F 조건별로 확인합니다."""

import ast
import hashlib
import importlib.metadata
import uuid

import pymupdf
import pytest
from conftest import REPO_ROOT, make_pdf

from pdf_parser import (
    PARSER_VERSION,
    DocRef,
    DocumentFileNotFoundError,
    DocumentHashMismatchError,
    DocumentNotParsedError,
    DocumentVersionMismatchError,
    InMemoryPageStore,
    JsonDirPageStore,
    PdfPageService,
    PdfParseError,
)

DOC_ID = uuid.UUID("00000000-0000-4000-8000-00000000d001")


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def service():
    return PdfPageService(InMemoryPageStore())


def _db_parser_version_length() -> int:
    """backend 모델 document_pages.parser_version의 String(n) 길이를 소스에서 읽습니다 (신예림, #24)."""
    tree = ast.parse((REPO_ROOT / "backend" / "app" / "db" / "models" / "search.py").read_text(encoding="utf-8"))
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DocumentPage"):
        for stmt in cls.body:
            if isinstance(stmt, ast.AnnAssign) and getattr(stmt.target, "id", None) == "parser_version":
                return next(a.args[0].value for a in stmt.value.args if getattr(a.func, "id", None) == "String")
    raise AssertionError("DocumentPage.parser_version을 찾지 못했습니다")


def test_parser_version_fits_db_column_and_installed_pymupdf():
    assert len(PARSER_VERSION) <= _db_parser_version_length()
    assert PARSER_VERSION.startswith(f"pymupdf{importlib.metadata.version('pymupdf')}-mupdf{pymupdf.VersionFitz}-")


def test_parse_then_get_returns_saved_pages(service, tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["first page", "second page"])
    parsed = service.parse_document(pdf, DOC_ID, "v1.0")
    ref = DocRef(DOC_ID, "v1.0", _sha(pdf))

    pages = service.get_document_pages(ref)

    assert parsed.document == ref
    assert [p.page for p in pages] == [1, 2]
    assert "first page" in pages[0].text and "second page" in pages[1].text
    assert all(p.document == ref and p.parser_version == PARSER_VERSION for p in pages)


def test_pages_start_at_one_and_ascend(service, tmp_path):
    pdf = make_pdf(tmp_path / "many.pdf", [f"content of page {n}" for n in range(1, 8)])
    service.parse_document(pdf, DOC_ID, "v1.0")

    pages = service.get_document_pages(DocRef(DOC_ID, "v1.0", _sha(pdf)))

    assert [p.page for p in pages] == list(range(1, 8))
    assert [f"page {p.page}" in p.text for p in pages] == [True] * 7


def test_text_is_raw_extraction_without_rewriting(service, tmp_path):
    pdf = make_pdf(tmp_path / "raw.pdf", ["Line A  with   spaces\nLine B: 99.2 / 100.1 / 99.6 %"])
    service.parse_document(pdf, DOC_ID, "v1.0")

    page = service.get_document_pages(DocRef(DOC_ID, "v1.0", _sha(pdf)))[0]

    with pymupdf.open(pdf) as doc:
        assert page.text == doc[0].get_text("text", sort=True)


def test_empty_page_is_kept_with_empty_text(service, tmp_path):
    pdf = make_pdf(tmp_path / "blank.pdf", ["before", "", "after"])
    service.parse_document(pdf, DOC_ID, "v1.0")

    pages = service.get_document_pages(DocRef(DOC_ID, "v1.0", _sha(pdf)))

    assert [p.page for p in pages] == [1, 2, 3]
    assert pages[1].text.strip() == ""
    assert "after" in pages[2].text


def test_table_cell_text_is_extracted_row_by_row(service, tmp_path):
    rows = [["Item", "Spec", "Result"], ["pH", "5.0-7.0", "6.2"], ["Assay", "98.0-102.0", "99.6"]]
    pdf = tmp_path / "table.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                rect = pymupdf.Rect(72 + 150 * c, 100 + 30 * r, 72 + 150 * (c + 1), 100 + 30 * (r + 1))
                page.draw_rect(rect)
                page.insert_textbox(rect + (4, 8, -4, 0), cell)
        doc.save(pdf)
    service.parse_document(pdf, DOC_ID, "v1.0")

    text = service.get_document_pages(DocRef(DOC_ID, "v1.0", _sha(pdf)))[0].text
    lines = [line.split() for line in text.splitlines() if line.strip()]

    assert lines == rows


def test_not_parsed_document_raises_instead_of_empty_list(service):
    with pytest.raises(DocumentNotParsedError):
        service.get_document_pages(DocRef(DOC_ID, "v1.0", "0" * 64))


def test_hash_mismatch_raises(service, tmp_path):
    pdf = make_pdf(tmp_path / "h.pdf", ["hash check"])
    service.parse_document(pdf, DOC_ID, "v1.0")

    with pytest.raises(DocumentHashMismatchError) as exc:
        service.get_document_pages(DocRef(DOC_ID, "v1.0", "f" * 64))

    assert exc.value.actual == _sha(pdf)


def test_missing_ref_hash_is_a_mismatch(service, tmp_path):
    pdf = make_pdf(tmp_path / "n.pdf", ["no hash"])
    service.parse_document(pdf, DOC_ID, "v1.0")

    with pytest.raises(DocumentHashMismatchError):
        service.get_document_pages(DocRef(DOC_ID, "v1.0", None))


def test_file_changed_after_parse(service, tmp_path):
    pdf = make_pdf(tmp_path / "c.pdf", ["old content"])
    service.parse_document(pdf, DOC_ID, "v1.0")
    old_sha = _sha(pdf)
    make_pdf(pdf, ["new content"])  # 같은 경로, 다른 내용
    new_sha = _sha(pdf)

    # 옛 해시로 요청: 실제 파일과 다름
    with pytest.raises(DocumentHashMismatchError):
        service.get_document_pages(DocRef(DOC_ID, "v1.0", old_sha))
    # 새 해시로 요청: 새 파일은 아직 파싱 전
    with pytest.raises(DocumentNotParsedError):
        service.get_document_pages(DocRef(DOC_ID, "v1.0", new_sha))

    service.parse_document(pdf, DOC_ID, "v1.0")
    assert "new content" in service.get_document_pages(DocRef(DOC_ID, "v1.0", new_sha))[0].text


def test_version_mismatch_raises(service, tmp_path):
    pdf = make_pdf(tmp_path / "v.pdf", ["version"])
    service.parse_document(pdf, DOC_ID, "v1.0")

    with pytest.raises(DocumentVersionMismatchError):
        service.get_document_pages(DocRef(DOC_ID, "v2.0", _sha(pdf)))


def test_missing_source_file_raises(service, tmp_path):
    pdf = make_pdf(tmp_path / "gone.pdf", ["gone"])
    service.parse_document(pdf, DOC_ID, "v1.0")
    sha = _sha(pdf)
    pdf.unlink()

    with pytest.raises(DocumentFileNotFoundError):
        service.get_document_pages(DocRef(DOC_ID, "v1.0", sha))


def test_corrupt_pdf_raises_parse_error(service, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7 not really a pdf")

    with pytest.raises(PdfParseError):
        service.parse_document(bad, DOC_ID, "v1.0")


def test_json_store_survives_new_instance(tmp_path):
    pdf = make_pdf(tmp_path / "j.pdf", ["persisted page one", "persisted page two"])
    store_dir = tmp_path / "store"
    PdfPageService(JsonDirPageStore(store_dir)).parse_document(pdf, DOC_ID, "v1.0")

    pages = PdfPageService(JsonDirPageStore(store_dir)).get_document_pages(DocRef(DOC_ID, "v1.0", _sha(pdf)))

    assert [p.page for p in pages] == [1, 2]
    assert "persisted page two" in pages[1].text
    assert not list(store_dir.rglob("*.tmp"))
