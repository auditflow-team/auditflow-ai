"""파서를 Context Checker(신예림, #23)의 page_source로 연결해 봅니다.

backend 코드는 고치지 않고 import만 합니다. Context Checker는 rule_engine.DocRef(document_id: uuid.UUID)를
넘기고, 돌려받은 페이지의 DocRef를 타입까지 비교합니다.
"""

import hashlib

import pytest
from app.db.enums import RuleErrorCode
from app.governance.context_checker import run_context_checks
from app.governance.rule_engine import DocRef as BackendDocRef

from pdf_parser import InMemoryPageStore, PdfPageService

# 더미 데이터에서 본문에 누락이 적힌 문서 (dummy README §5, docs/context-checker.md 평가표)
EXPECTED_DOC_MISSING = {"DOC-025", "DOC-041", "DOC-078"}


@pytest.fixture(scope="module")
def service(dummy_documents):
    svc = PdfPageService(InMemoryPageStore())
    for doc_id, version, path in dummy_documents.values():
        svc.parse_document(path, doc_id, version)
    return svc


def _backend_ref(dummy_documents, key, sha256=None) -> BackendDocRef:
    doc_id, version, path = dummy_documents[key]
    return BackendDocRef(doc_id, version, sha256 or hashlib.sha256(path.read_bytes()).hexdigest())


def test_context_checker_finds_the_three_missing_documents(dummy_documents, service):
    refs = {key: _backend_ref(dummy_documents, key) for key in dummy_documents}

    run = run_context_checks(refs.values(), page_source=service.get_document_pages)

    by_id = {str(ref.document_id): key for key, ref in refs.items()}
    flagged = {by_id[str(f.document.document_id)] for f in run.findings if f.error_code == RuleErrorCode.DOC_MISSING}
    assert run.status == "RUN"
    assert run.unavailable == ()
    assert flagged == EXPECTED_DOC_MISSING
    # 파서 오류·버전 섞임·빈 본문이면 CTX-00(POTENTIAL_GAP)이 나오는데, 정상 연결이면 없어야 함
    assert not [f for f in run.findings if f.rule_id == "CTX-00"]
    assert set(run.parser_versions) == {str(r.document_id) for r in refs.values()}


def test_findings_cite_page_numbers(dummy_documents, service):
    run = run_context_checks([_backend_ref(dummy_documents, "DOC-041")], page_source=service.get_document_pages)

    assert run.findings
    assert all("p." in f.message or "페이지 경계" in f.message for f in run.findings)


def test_parser_errors_reach_context_checker_as_unavailable(dummy_documents, service):
    wrong_hash = _backend_ref(dummy_documents, "DOC-036", sha256="0" * 64)

    run = run_context_checks([wrong_hash], page_source=service.get_document_pages)

    assert run.unavailable == (str(wrong_hash.document_id),)
    assert [f.rule_id for f in run.findings] == ["CTX-00"]
    assert "DocumentHashMismatchError" in run.findings[0].message


def test_unparsed_document_reaches_context_checker_as_unavailable(dummy_documents):
    empty = PdfPageService(InMemoryPageStore())

    run = run_context_checks([_backend_ref(dummy_documents, "DOC-025")], page_source=empty.get_document_pages)

    assert len(run.unavailable) == 1
    assert "DocumentNotParsedError" in run.findings[0].message
