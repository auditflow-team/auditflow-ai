"""Synthetic PDFs only; no document corpus, labels, model or DB required."""

from dataclasses import replace
import hashlib
import uuid

import pymupdf
import pytest

from pdf_parser import InMemoryPageStore, PdfPageService
from pdf_parser.models import DocRef
from scripts.ingest_document_pages import IngestionError, _pdf_path, checked_ref, validate_pages


@pytest.fixture
def synthetic_pdf(tmp_path):
    path = tmp_path / "synthetic.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "합성 문서: 첨부 누락 1건", fontname="korea")
        pdf.new_page()  # middle blank page
        pdf.new_page().insert_text((72, 72), "last visible page")
        pdf.new_page()  # trailing blank page must not disappear
        pdf.save(path)
    ref = DocRef(uuid.uuid4(), "v1.0", hashlib.sha256(path.read_bytes()).hexdigest())
    return path, ref


@pytest.fixture
def parsed_pdf(synthetic_pdf):
    path, ref = synthetic_pdf
    parsed = PdfPageService(InMemoryPageStore()).parse_document(path, ref.document_id, ref.version)
    return parsed, ref


def test_synthetic_korean_and_all_blank_pages(parsed_pdf):
    parsed, ref = parsed_pdf
    validate_pages(parsed, ref, 4)
    assert [p.page for p in parsed.pages] == [1, 2, 3, 4]
    assert "합성 문서: 첨부 누락 1건" in parsed.pages[0].text
    assert parsed.pages[1].text == parsed.pages[3].text == ""
    assert "last visible page" in parsed.pages[2].text


@pytest.mark.parametrize("field,value", [
    ("document_id", "DOC-001"), ("version", ""), ("version", "x" * 33),
    ("sha256", None), ("sha256", "A" * 64), ("sha256", "a" * 63),
])
def test_invalid_ref_rejected(parsed_pdf, field, value):
    _, ref = parsed_pdf
    with pytest.raises(IngestionError):
        checked_ref(replace(ref, **{field: value}))


@pytest.mark.parametrize("field,value", [
    ("document_id", uuid.UUID(int=0)), ("version", "v2.0"), ("sha256", "f" * 64),
])
def test_document_and_individual_page_ref_mismatch(parsed_pdf, field, value):
    parsed, ref = parsed_pdf
    wrong = replace(ref, **{field: value})
    with pytest.raises(IngestionError):
        validate_pages(replace(parsed, document=wrong), ref, 4)
    pages = (replace(parsed.pages[0], document=wrong), *parsed.pages[1:])
    with pytest.raises(IngestionError):
        validate_pages(replace(parsed, pages=pages), ref, 4)


@pytest.mark.parametrize("numbers", [[], [1, 2, 3], [1, 2, 2, 4], [0, 1, 2, 3],
                                          [1, 2, 4, 5], [4, 3, 2, 1], [True, 2, 3, 4]])
def test_missing_duplicate_or_invalid_pages_rejected(parsed_pdf, numbers):
    parsed, ref = parsed_pdf
    pages = tuple(replace(parsed.pages[0], page=n) for n in numbers)
    with pytest.raises(IngestionError):
        validate_pages(replace(parsed, pages=pages), ref, 4)


@pytest.mark.parametrize("version", ["", "x" * 33, "different-parser"])
def test_bad_parser_version_rejected(parsed_pdf, version):
    parsed, ref = parsed_pdf
    with pytest.raises(IngestionError):
        validate_pages(replace(parsed, parser_version=version), ref, 4)


def test_mixed_parser_versions_and_non_string_text_rejected(parsed_pdf):
    parsed, ref = parsed_pdf
    for changed in (replace(parsed.pages[0], parser_version="other"), replace(parsed.pages[0], text=None)):
        with pytest.raises(IngestionError):
            validate_pages(replace(parsed, pages=(changed, *parsed.pages[1:])), ref, 4)


@pytest.mark.parametrize("timestamp", ["invalid", "2026-11-09T12:00:00"])
def test_invalid_parse_timestamp_rejected(parsed_pdf, timestamp):
    parsed, ref = parsed_pdf
    with pytest.raises(IngestionError):
        validate_pages(replace(parsed, parsed_at=timestamp), ref, 4)


def test_storage_path_must_be_registered_pdf_inside_root(synthetic_pdf, tmp_path):
    path, _ = synthetic_pdf
    assert _pdf_path(tmp_path, path.name) == path
    for name in (None, str(path), "../outside.pdf"):
        with pytest.raises((IngestionError, FileNotFoundError)):
            _pdf_path(tmp_path, name)
    non_pdf = tmp_path / "not-pdf.txt"
    non_pdf.write_text("not a PDF")
    with pytest.raises(IngestionError):
        _pdf_path(tmp_path, non_pdf.name)
