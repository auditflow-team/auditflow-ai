"""DB document_pages 읽기 (app.governance.document_pages) 테스트. 적재는 최윤지 코드라 여기서는 행을 직접 넣습니다.

최윤지 확인 요청 4가지: 문서 ID·페이지 연결, 버전·본문 일치, (권한은 호출자), 못 찾으면 임의 텍스트로 대체하지 않음.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy.orm import Session
from support_people import test_assignment, test_auditor

from app.db.models import ActionItem, AuditRequest, AuditSession, Document, DocumentPage
from app.governance.audit_trail import ActorContext
from app.governance.document_pages import (
    IncompletePages,
    MixedParserVersions,
    PagesNotStored,
    StaleDocRef,
    db_page_source,
    load_document_pages,
)
from app.governance.evidence import select_evidence, submit_evidence
from app.governance.rule_engine import DocRef

ACTOR = ActorContext("val-1", "ASSIGNEE", "VALIDATION")


def _doc(engine, **kw) -> DocRef:
    doc_id = uuid.uuid4()
    values = dict(
        id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
        sha256=doc_id.hex * 2, title="VR", document_type="Validation", evidence_type_code="VALIDATION",
        approval_status="APPROVED", effective_from=date(2025, 8, 1), product_code="P-01", lot_code="L-2507",
        change_number="CHG-2507", owner_department="VALIDATION", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
    )  # fmt: skip
    values.update(kw)
    with Session(engine) as s, s.begin():
        s.add(Document(**values))
    return DocRef(doc_id, values["version"], values["sha256"])


def _store(engine, ref, texts, parser_version="parser-test-1"):
    """적재(최윤지)가 남기는 모양 그대로 행을 넣음: 문서 버전 1건의 페이지 전부, 같은 parser_version."""
    with Session(engine) as s, s.begin():
        s.add_all(DocumentPage(document_id=ref.document_id, document_sha256=ref.sha256, page=no, text=text,
                               parser_version=parser_version) for no, text in enumerate(texts, start=1))  # fmt: skip


def _load(engine, ref):
    with Session(engine) as s:
        return load_document_pages(s, ref)


def test_pages_come_back_in_order_with_the_requested_ref(migrated_db):
    ref = _doc(migrated_db)
    _store(migrated_db, ref, ["첫 페이지", "둘째 페이지", ""])
    pages = _load(migrated_db, ref)
    assert [(p.page, p.text) for p in pages] == [(1, "첫 페이지"), (2, "둘째 페이지"), (3, "")]
    assert all(p.document == ref and p.parser_version == "parser-test-1" for p in pages)


def test_stale_version_or_hash_is_refused(migrated_db):
    ref = _doc(migrated_db)
    _store(migrated_db, ref, ["본문"])
    for stale in (DocRef(ref.document_id, "v0.9", ref.sha256), DocRef(ref.document_id, ref.version, "b" * 64),
                  DocRef(ref.document_id, ref.version, None)):  # fmt: skip
        with pytest.raises(StaleDocRef):
            _load(migrated_db, stale)


def test_pages_of_an_older_file_are_not_mixed_in(migrated_db):
    # 같은 문서의 예전 파일(다른 해시)로 파싱한 페이지가 남아 있어도 현재 해시의 페이지만 읽음
    ref = _doc(migrated_db)
    with Session(migrated_db) as s, s.begin():
        s.add(DocumentPage(document_id=ref.document_id, document_sha256="c" * 64, page=1, text="예전 파일 본문",
                           parser_version="old"))  # fmt: skip
    with pytest.raises(PagesNotStored):  # 현재 해시의 페이지가 없으면 예전 본문으로 대신하지 않음
        _load(migrated_db, ref)
    _store(migrated_db, ref, ["현재 파일 본문"])
    assert [p.text for p in _load(migrated_db, ref)] == ["현재 파일 본문"]


def test_unknown_document_or_missing_pages_raise_instead_of_empty(migrated_db):
    with pytest.raises(PagesNotStored):
        _load(migrated_db, DocRef(uuid.uuid4(), "v1.0", "a" * 64))
    with pytest.raises(PagesNotStored):
        _load(migrated_db, DocRef("not-a-uuid", "v1.0", "a" * 64))
    with pytest.raises(PagesNotStored):
        _load(migrated_db, _doc(migrated_db))


def test_gap_in_page_numbers_is_incomplete(migrated_db):
    ref = _doc(migrated_db)
    with Session(migrated_db) as s, s.begin():
        for no in (1, 3):
            s.add(DocumentPage(document_id=ref.document_id, document_sha256=ref.sha256, page=no, text="x",
                               parser_version="p"))  # fmt: skip
    with pytest.raises(IncompletePages):
        _load(migrated_db, ref)


def test_mixed_parser_versions_are_not_joined(migrated_db):
    # 일부 페이지만 다른 파서 버전으로 바뀌어 있으면 이어 붙여 판정하지 않음 (최윤지: parser_version 차이 고려)
    ref = _doc(migrated_db)
    with Session(migrated_db) as s, s.begin():
        for no, version in ((1, "parser-1"), (2, "parser-2")):
            s.add(DocumentPage(document_id=ref.document_id, document_sha256=ref.sha256, page=no, text="x",
                               parser_version=version))  # fmt: skip
    with pytest.raises(MixedParserVersions):
        _load(migrated_db, ref)


def _item(engine) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED",
                          evidence_type_codes=["VALIDATION"], product_code="P-01", lot_code="L-2507",
                          change_number="CHG-2507", **test_assignment(s))  # fmt: skip
        s.add(item)
        s.flush()
        return item.id


def _submit_with_db_pages(engine, item_id, refs):
    with Session(engine) as s, s.begin():
        for ref in refs:
            select_evidence(s, item_id, ref, actor=ACTOR)
    with Session(engine) as s, s.begin():
        return submit_evidence(s, item_id, actor=ACTOR, page_source=db_page_source(s))


def test_submission_reads_stored_pages_and_points_to_the_page(migrated_db):
    item_id = _item(migrated_db)
    stated, missing = _doc(migrated_db), _doc(migrated_db)
    _store(migrated_db, stated, ["정상 본문", "첨부 목록 현재 상태 누락 1건"])
    result = _submit_with_db_pages(migrated_db, item_id, [stated, missing])
    by_doc = {}
    for f in result.validation.findings:
        if f.document is not None:
            by_doc.setdefault(f.document.document_id, []).append(f)
    assert any(f.error_code == "DOC_MISSING" and "p.2" in f.message for f in by_doc[stated.document_id])
    # 페이지가 없는 문서는 임의 텍스트로 통과시키지 않고 '본문을 받지 못함' 경고
    [gap] = by_doc[missing.document_id]
    assert (gap.error_code, gap.rule_id) == ("POTENTIAL_GAP", "CTX-00") and "PagesNotStored" in gap.message
