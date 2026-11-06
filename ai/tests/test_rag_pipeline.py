"""Failure reports and corpus input/hash checks without real model downloads."""

import hashlib
import json
from pathlib import Path
import uuid

import pytest

from conftest import make_pdf
from rag_step1.embedding import EmbeddingSpec
from rag_step1.pipeline import run_index
from rag_step1.store import DocumentSource, StaleDocument


class Store:
    experiment = "structure"

    def __init__(self, source):
        self.source = source

    def sources(self):
        return [self.source]

    def complete(self, *args):
        return False

    def replace(self, *args):
        pytest.fail("Failing inference must not write anything")


class BrokenEmbedder:
    spec = EmbeddingSpec("a" * 40)

    def encode(self, texts):
        raise RuntimeError("inference unavailable")


def test_failure_report_is_atomic_and_recoverable(tmp_path):
    pdf = make_pdf(tmp_path / "DOC-999_test.pdf", ["1. Purpose\n\nSource only P-01"])
    source = DocumentSource(uuid.uuid4(), "DOC-999", "v1.0", hashlib.sha256(pdf.read_bytes()).hexdigest())
    report = tmp_path / "run.json"
    with pytest.raises(RuntimeError):
        run_index(Store(source), BrokenEmbedder(), tmp_path, report, expected_documents=1)
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["status"] == "failed" and result["error_type"] == "RuntimeError"
    assert result["written_documents"] == result["chunks"] == 0
    assert result["profile"]["peak_rss_bytes"] > 0
    assert not report.with_suffix(".json.tmp").exists()


def test_pdf_hash_mismatch_stops_before_embedding(tmp_path):
    make_pdf(tmp_path / "DOC-999_test.pdf", ["Changed file"])
    source = DocumentSource(uuid.uuid4(), "DOC-999", "v1.0", "a" * 64)
    with pytest.raises(StaleDocument):
        run_index(Store(source), BrokenEmbedder(), tmp_path, tmp_path / "run.json", expected_documents=1)


def test_corpus_count_must_match(tmp_path):
    source = DocumentSource(uuid.uuid4(), "DOC-999", "v1.0", "a" * 64)
    with pytest.raises(ValueError, match="109"):
        run_index(Store(source), BrokenEmbedder(), tmp_path, tmp_path / "run.json")
