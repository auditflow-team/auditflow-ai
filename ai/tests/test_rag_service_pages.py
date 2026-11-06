"""rag_service.pages: temporary on-demand PDF page source (real small PDFs, no DB)."""

import hashlib
from pathlib import Path
import threading
import uuid

import pytest

from conftest import make_pdf
from pdf_parser import (DocRef, DocumentFileNotFoundError, DocumentHashMismatchError, DocumentNotParsedError,
                        DocumentVersionMismatchError)
from rag_service.pages import StoredPdfPageSource

DOC = uuid.uuid4()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def storage(tmp_path):
    root = tmp_path / "storage"
    root.mkdir()
    pdf = make_pdf(root / "DOC-001_a.pdf", ["first page text", "", "third page text"])
    return root, pdf


def source_for(root, rows):
    calls = []

    def locate(document_id):
        calls.append(document_id)
        return rows.get(document_id)
    return StoredPdfPageSource(root, locate), calls


def test_pages_are_parsed_on_demand_from_the_stored_pdf_and_reused(storage):
    root, pdf = storage
    source, calls = source_for(root, {DOC: ("DOC-001_a.pdf", "v1.0")})
    ref = DocRef(DOC, "v1.0", sha(pdf))
    pages = source(ref)
    assert [(p.page, p.text.strip()) for p in pages] == [(1, "first page text"), (2, ""), (3, "third page text")]
    assert all(p.document == ref and p.parser_version for p in pages)
    assert source.get_document_pages(ref) == pages and calls == [DOC]  # parsed once, then served from memory


def test_a_ref_whose_hash_differs_from_the_real_file_is_refused(storage):
    root, pdf = storage
    source, _ = source_for(root, {DOC: ("DOC-001_a.pdf", "v1.0")})
    with pytest.raises(DocumentHashMismatchError):
        source(DocRef(DOC, "v1.0", "0" * 64))


def test_a_file_changed_after_parsing_is_not_served_for_the_old_hash(storage):
    root, pdf = storage
    source, _ = source_for(root, {DOC: ("DOC-001_a.pdf", "v1.0")})
    old = DocRef(DOC, "v1.0", sha(pdf))
    source(old)
    make_pdf(pdf, ["replaced content"])
    with pytest.raises(DocumentHashMismatchError):
        source(old)
    new_pages = source(DocRef(DOC, "v1.0", sha(pdf)))  # the new file is parsed for its own hash
    assert [p.text.strip() for p in new_pages] == ["replaced content"]


def test_version_mismatch_is_refused(storage):
    root, pdf = storage
    source, _ = source_for(root, {DOC: ("DOC-001_a.pdf", "v2.0")})
    with pytest.raises(DocumentVersionMismatchError):
        source(DocRef(DOC, "v1.0", sha(pdf)))


@pytest.mark.parametrize("row,error", [(None, DocumentNotParsedError), (("", "v1.0"), DocumentFileNotFoundError),
                                       (("missing.pdf", "v1.0"), DocumentFileNotFoundError),
                                       (("../outside.pdf", "v1.0"), DocumentFileNotFoundError)])
def test_unregistered_or_missing_or_escaping_files_raise_and_never_produce_text(storage, tmp_path, row, error):
    root, pdf = storage
    make_pdf(tmp_path / "outside.pdf", ["secret"])  # exists, but outside the storage folder
    source, _ = source_for(root, {DOC: row} if row else {})
    with pytest.raises(error):
        source(DocRef(DOC, "v1.0", sha(pdf)))


def test_missing_storage_folder_is_refused(tmp_path):
    with pytest.raises(DocumentFileNotFoundError):
        StoredPdfPageSource(tmp_path / "nope", lambda d: None)


def test_concurrent_first_requests_parse_once(storage):
    root, pdf = storage
    source, calls = source_for(root, {DOC: ("DOC-001_a.pdf", "v1.0")})
    ref = DocRef(DOC, "v1.0", sha(pdf))
    results, barrier = [], threading.Barrier(8)

    def worker():
        barrier.wait()
        results.append(source(ref))
    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 8 and all(r == results[0] for r in results)
    assert calls == [DOC]  # the lock made the other threads reuse the first parse
