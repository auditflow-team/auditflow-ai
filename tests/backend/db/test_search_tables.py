"""검색용 테이블(document_pages·document_chunks) 마이그레이션·제약 테스트."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentChunk, DocumentPage
from app.db.models.search import EMBEDDING_DIM

SHA = "a" * 64


def _doc(engine) -> uuid.UUID:
    doc_id = uuid.uuid4()
    with Session(engine) as s, s.begin():
        s.add(
            Document(
                id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
                sha256=SHA, title="t", document_type="Validation", approval_status="APPROVED",
                owner_department="QA", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={},
            )  # fmt: skip
        )
    return doc_id


def _chunk(doc_id, **kw) -> DocumentChunk:
    values = dict(
        document_id=doc_id, document_sha256=SHA, chunk_index=0, page_start=1, page_end=1, text="본문",
        index_text="문맥 + 본문", embedding=[0.1] * EMBEDDING_DIM, embedding_model="BAAI/bge-m3",
        chunker_version="chunker-1",
    )  # fmt: skip
    values.update(kw)
    return DocumentChunk(**values)


def test_embedding_column_has_expected_dimension(migrated_db):
    # alembic check는 vector 타입 차이를 감지하지 못하므로(타입 판별 불가) 실제 컬럼 타입을 직접 확인
    with migrated_db.connect() as conn:
        col_type = conn.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'document_chunks'::regclass AND attname = 'embedding'"
            )
        ).scalar_one()
    assert col_type == f"vector({EMBEDDING_DIM})"


def test_pages_and_chunks_round_trip(migrated_db):
    doc_id = _doc(migrated_db)
    with Session(migrated_db) as s, s.begin():
        s.add_all([
            DocumentPage(document_id=doc_id, document_sha256=SHA, page=1, text="", parser_version="p-1"),  # 빈 페이지 허용
            DocumentPage(document_id=doc_id, document_sha256=SHA, page=2, text="누락 1건", parser_version="p-1"),
        ])  # fmt: skip
        s.add(_chunk(doc_id))
    with Session(migrated_db) as s:
        assert [p.page for p in s.query(DocumentPage).order_by(DocumentPage.page)] == [1, 2]
        [chunk] = s.query(DocumentChunk).all()
        assert chunk.page_end == 1
        dims = s.execute(text("SELECT vector_dims(embedding) FROM document_chunks")).scalar_one()
        assert dims == EMBEDDING_DIM


@pytest.mark.parametrize(
    ("make", "error"),
    [
        (lambda d: DocumentPage(document_id=d, document_sha256=SHA, page=0, text="x", parser_version="p"), IntegrityError),
        (lambda d: DocumentPage(document_id=uuid.uuid4(), document_sha256=SHA, page=1, text="x", parser_version="p"), IntegrityError),
        (lambda d: _chunk(d, page_start=3, page_end=2), IntegrityError),
        (lambda d: _chunk(d, page_start=0, page_end=0), IntegrityError),
        (lambda d: _chunk(d, embedding=[0.1] * (EMBEDDING_DIM - 1)), DBAPIError),  # 차원이 다르면 DB가 거부
    ],
    ids=["page-0", "unknown-document", "page-range-reversed", "page-start-0", "wrong-dimension"],
)
def test_constraints_reject_invalid_rows(migrated_db, make, error):
    doc_id = _doc(migrated_db)
    with pytest.raises(error):
        with Session(migrated_db) as s, s.begin():
            s.add(make(doc_id))


def test_duplicate_page_and_chunk_index_are_rejected(migrated_db):
    doc_id = _doc(migrated_db)
    page = dict(document_id=doc_id, document_sha256=SHA, page=1, text="x", parser_version="p")
    with Session(migrated_db) as s, s.begin():
        s.add(DocumentPage(**page))
        s.add(_chunk(doc_id))
    with pytest.raises(IntegrityError):
        with Session(migrated_db) as s, s.begin():
            s.add(DocumentPage(**page))
    with pytest.raises(IntegrityError):
        with Session(migrated_db) as s, s.begin():
            s.add(_chunk(doc_id))
    # 다른 파일 해시(파일 교체)는 같은 페이지 번호로 따로 저장할 수 있음
    with Session(migrated_db) as s, s.begin():
        s.add(DocumentPage(**{**page, "document_sha256": "b" * 64}))
