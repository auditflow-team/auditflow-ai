"""Real PostgreSQL tests with a private fixture, NEVER backend's migrated_db.

No Alembic, no DROP/TRUNCATE of shared tables. Refuse any endpoint except this
task's dedicated loopback database BEFORE connection/DDL. Create a random schema
and the two existing model tables there; dispose of only that schema afterwards.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import json
import subprocess
import sys
import threading
import uuid

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.models import Document, DocumentPage
from pdf_parser import PdfPageService
from scripts import ingest_document_pages as ingestion
from test_document_pages_ingestion import synthetic_pdf  # noqa: F401 (shared synthetic fixture)

DATABASE = "auditflow_document_pages_test"
PORT = 55439


def checked_test_url(value):
    if not value:
        raise ValueError("Set DOCUMENT_PAGES_TEST_URL to the dedicated ephemeral PostgreSQL endpoint")
    url = make_url(value)
    if (url.drivername != "postgresql+psycopg" or url.host != "127.0.0.1" or url.port != PORT
            or url.database != DATABASE or url.username != "page_ingest_test" or url.query):
        raise ValueError("Refusing a database other than the dedicated document-pages test endpoint")
    return url


@pytest.fixture
def page_db():
    url = checked_test_url(os.environ.get("DOCUMENT_PAGES_TEST_URL"))
    engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 3})
    # Use a unique schema but production SQL deliberately names public. Translate
    # only those fixed SQL prefixes in this test engine; production is unchanged.
    schema = "page_ingest_" + uuid.uuid4().hex
    with engine.begin() as conn:
        actual = conn.execute(text("SELECT current_database(), current_user")).one()
        assert tuple(actual) == (DATABASE, "page_ingest_test"), "Wrong server identity: no DDL executed"
        assert conn.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")).scalar_one() == 0
        conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
        Document.__table__.create(conn)
        DocumentPage.__table__.create(conn)

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def private_schema(conn, cursor, statement, parameters, context, executemany):
        return statement.replace("public.documents", f'"{schema}".documents').replace(
            "public.document_pages", f'"{schema}".document_pages'
        ), parameters

    try:
        yield engine
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()


@pytest.fixture
def registered(page_db, synthetic_pdf):
    path, ref = synthetic_pdf
    with page_db.begin() as conn:
        conn.execute(text(
            "INSERT INTO public.documents (id,doc_key,document_number,version,sha256,file_name,title,"
            "document_type,approval_status,owner_department,disclosure_class,raw_metadata) "
            "VALUES (:id,'TEST-001','TEST-001',:version,:sha,:name,'synthetic','SOP','APPROVED',"
            "'QA','AUDIT_DISCLOSABLE','{}')"
        ), {"id": ref.document_id, "version": ref.version, "sha": ref.sha256, "name": path.name})
    return path, ref


def ingest(engine, path, ref):
    return ingestion.ingest_document(engine, ref, path.parent, expected_database=DATABASE)


def rows(engine):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(
            "SELECT document_id,document_sha256,page,text,parser_version,parsed_at "
            "FROM public.document_pages ORDER BY document_id,document_sha256,page"
        ))]


def document(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT * FROM public.documents")).one()


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://page_ingest_test@127.0.0.1:5432/auditflow",
    "postgresql+psycopg://page_ingest_test@127.0.0.1:55439/auditflow_rag_structure",
    "postgresql+psycopg://page_ingest_test@localhost:55439/auditflow_document_pages_test",
    "postgresql+psycopg://page_ingest_test@127.0.0.1:55439/auditflow_document_pages_test?host=other",
])
def test_unsafe_test_targets_rejected_before_connection(url):
    with pytest.raises(ValueError):
        checked_test_url(url)


def test_real_roundtrip_idempotent_including_timestamps(page_db, registered):
    path, ref = registered
    before = document(page_db)
    assert ingest(page_db, path, ref).status == "written"
    saved = rows(page_db)
    assert [r[2] for r in saved] == [1, 2, 3, 4]
    assert "합성 문서: 첨부 누락 1건" in saved[0][3]
    assert saved[1][3] == saved[3][3] == ""
    assert len({r[5] for r in saved}) == 1
    assert ingest(page_db, path, ref).status == "unchanged"
    assert rows(page_db) == saved  # every field, including parsed_at
    assert document(page_db) == before


@pytest.mark.parametrize("field,value", [
    ("document_id", uuid.UUID(int=0)), ("version", "v2.0"), ("sha256", "f" * 64),
])
def test_db_docref_mismatch_writes_nothing(page_db, registered, field, value):
    path, ref = registered
    with pytest.raises(ingestion.IngestionError):
        ingest(page_db, path, replace(ref, **{field: value}))
    assert rows(page_db) == []


def test_actual_pdf_sha_mismatch_and_wrong_database_write_nothing(page_db, registered):
    path, ref = registered
    with pytest.raises(ingestion.IngestionError, match="database"):
        ingestion.ingest_document(page_db, ref, path.parent, expected_database="wrong_database")
    path.write_bytes(path.read_bytes() + b"\nchanged")
    with pytest.raises(ingestion.IngestionError, match="Actual PDF SHA"):
        ingest(page_db, path, ref)
    assert rows(page_db) == []


def test_reparse_removes_residual_pages_and_retains_old_hash(page_db, registered):
    path, ref = registered
    ingest(page_db, path, ref)
    with page_db.begin() as conn:
        # Simulate a prior incomplete/older parser result with an extra last page.
        conn.execute(text("INSERT INTO public.document_pages VALUES (:id,:sha,5,'stale','old',now())"),
                     {"id": ref.document_id, "sha": ref.sha256})
        conn.execute(text("INSERT INTO public.document_pages VALUES (:id,:sha,1,'history','old',now())"),
                     {"id": ref.document_id, "sha": "a" * 64})
    historical = next(r for r in rows(page_db) if r[1] == "a" * 64)
    assert ingest(page_db, path, ref).status == "written"
    after = rows(page_db)
    assert [r[2] for r in after if r[1] == ref.sha256] == [1, 2, 3, 4]
    assert next(r for r in after if r[1] == "a" * 64) == historical


def test_replaced_pdf_with_fewer_blank_pages_preserves_history(page_db, registered):
    import pymupdf
    from pdf_parser.extract import sha256_bytes

    path, ref = registered
    ingest(page_db, path, ref)
    historical = rows(page_db)
    replacement = path.parent / "shorter.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.new_page()
        pdf.save(replacement)
    new_ref = replace(ref, sha256=sha256_bytes(replacement.read_bytes()))
    with page_db.begin() as conn:
        conn.execute(text("UPDATE public.documents SET sha256=:sha,file_name=:name WHERE id=:id"),
                     {"sha": new_ref.sha256, "name": replacement.name, "id": ref.document_id})
    assert ingest(page_db, replacement, new_ref).pages == 2
    after = rows(page_db)
    assert [r for r in after if r[1] == ref.sha256] == historical
    current = [r for r in after if r[1] == new_ref.sha256]
    assert [r[2:4] for r in current] == [(1, ""), (2, "")]
    assert ingest(page_db, replacement, new_ref).status == "unchanged"


def test_other_document_pages_are_untouched(page_db, registered):
    path, ref = registered
    other_id = uuid.uuid4()
    with page_db.begin() as conn:
        conn.execute(text(
            "INSERT INTO public.documents (id,doc_key,document_number,version,sha256,title,"
            "document_type,approval_status,owner_department,disclosure_class,raw_metadata) "
            "VALUES (:id,'TEST-OTHER','TEST-OTHER','v1.0',:sha,'other','SOP','APPROVED',"
            "'QA','AUDIT_DISCLOSABLE','{}')"
        ), {"id": other_id, "sha": ref.sha256})
        conn.execute(text("INSERT INTO public.document_pages VALUES (:id,:sha,1,'other','old',now())"),
                     {"id": other_id, "sha": ref.sha256})
    other = rows(page_db)
    ingest(page_db, path, ref)
    assert [r for r in rows(page_db) if r[0] == other_id] == other


@pytest.mark.parametrize("damage", ["missing", "duplicate", "mixed_version", "parser_version"])
def test_invalid_parser_result_preserves_existing_rows(page_db, registered, monkeypatch, damage):
    path, ref = registered
    ingest(page_db, path, ref)
    before = rows(page_db)
    original = PdfPageService.parse_document

    def damaged(self, *args):
        parsed = original(self, *args)
        if damage == "missing":
            return replace(parsed, pages=parsed.pages[:-1])
        if damage == "duplicate":
            return replace(parsed, pages=(*parsed.pages[:-1], parsed.pages[0]))
        if damage == "mixed_version":
            first = replace(parsed.pages[0], document=replace(ref, version="v2.0"))
            return replace(parsed, pages=(first, *parsed.pages[1:]))
        return replace(parsed, parser_version="x" * 33)

    monkeypatch.setattr(PdfPageService, "parse_document", damaged)
    with pytest.raises(ingestion.IngestionError):
        ingest(page_db, path, ref)
    assert rows(page_db) == before


def test_insert_failure_rolls_back_delete_and_earlier_insert(page_db, registered):
    path, ref = registered
    # Seed a different complete result so replacement really deletes rows.
    with page_db.begin() as conn:
        conn.execute(text("INSERT INTO public.document_pages VALUES (:id,:sha,1,'old','old',now())"),
                     {"id": ref.document_id, "sha": ref.sha256})
        # Fault injection on the third physical page, in the private schema only.
        conn.execute(text("ALTER TABLE public.document_pages ADD CONSTRAINT injected_failure CHECK (page <> 3)"))
    before = rows(page_db)
    before_doc = document(page_db)
    with pytest.raises(IntegrityError):
        ingest(page_db, path, ref)
    assert rows(page_db) == before
    assert document(page_db) == before_doc


@pytest.mark.parametrize("assignment", [
    "version='v2.0'", "sha256=repeat('f',64)", "file_name='replacement.pdf'",
    "updated_at=updated_at+interval '1 second'", "title='changed without updating timestamp'",
])
def test_metadata_changed_during_parse_is_rejected(page_db, registered, monkeypatch, assignment):
    path, ref = registered
    ingest(page_db, path, ref)
    before = rows(page_db)
    original = PdfPageService.parse_document

    def change_metadata(self, *args):
        parsed = original(self, *args)
        with page_db.begin() as conn:
            conn.execute(text(f"UPDATE public.documents SET {assignment} WHERE id=:id"), {"id": ref.document_id})
        return parsed

    monkeypatch.setattr(PdfPageService, "parse_document", change_metadata)
    with pytest.raises(ingestion.IngestionError):
        ingest(page_db, path, ref)
    assert rows(page_db) == before


def test_pdf_changed_after_parse_is_rejected(page_db, registered, monkeypatch):
    path, ref = registered
    original = PdfPageService.parse_document

    def change_file(self, *args):
        parsed = original(self, *args)
        path.write_bytes(path.read_bytes() + b"\nchanged")
        return parsed

    monkeypatch.setattr(PdfPageService, "parse_document", change_file)
    with pytest.raises(ingestion.IngestionError, match="PDF changed"):
        ingest(page_db, path, ref)
    assert rows(page_db) == []


def test_metadata_update_is_blocked_while_writer_holds_row_lock(page_db, registered):
    path, ref = registered
    checked = []

    def attempt_update():
        with pytest.raises(DBAPIError) as error:
            with page_db.begin() as conn:
                conn.execute(text("SET LOCAL lock_timeout='200ms'"))
                conn.execute(text("UPDATE public.documents SET version='v2.0' WHERE id=:id"), {"id": ref.document_id})
        assert error.value.orig.sqlstate == "55P03"  # lock_not_available, not a connection failure

    with ThreadPoolExecutor(max_workers=1) as pool:
        @event.listens_for(page_db, "before_cursor_execute")
        def during_write(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("DELETE FROM") and "document_pages" in statement:
                pool.submit(attempt_update).result(timeout=5)
                checked.append(True)

        try:
            assert ingest(page_db, path, ref).status == "written"
        finally:
            event.remove(page_db, "before_cursor_execute", during_write)
    assert checked == [True]
    assert document(page_db).version == ref.version


def test_waiting_writer_revalidates_after_concurrent_metadata_commit(page_db, registered):
    path, ref = registered
    attempting_lock = threading.Event()

    @event.listens_for(page_db, "before_cursor_execute")
    def signal_lock(conn, cursor, statement, parameters, context, executemany):
        if "FOR UPDATE" in statement:
            attempting_lock.set()

    try:
        with ThreadPoolExecutor(max_workers=1) as pool, page_db.connect() as updater:
            transaction = updater.begin()
            updater.execute(text("UPDATE public.documents SET version='v2.0' WHERE id=:id"), {"id": ref.document_id})
            future = pool.submit(ingest, page_db, path, ref)
            try:
                assert attempting_lock.wait(5), "Writer did not reach the row lock"
            finally:
                transaction.commit()
            with pytest.raises(ingestion.IngestionError):
                future.result(timeout=5)
    finally:
        event.remove(page_db, "before_cursor_execute", signal_lock)
    assert rows(page_db) == []


def test_concurrent_identical_ingestion_serializes(page_db, registered, monkeypatch):
    path, ref = registered
    barrier = threading.Barrier(2)
    original = PdfPageService.parse_document

    def both_parsed(self, *args):
        parsed = original(self, *args)
        barrier.wait(timeout=5)
        return parsed

    monkeypatch.setattr(PdfPageService, "parse_document", both_parsed)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(ingest, page_db, path, ref) for _ in range(2)]
        assert sorted(f.result(timeout=10).status for f in futures) == ["unchanged", "written"]
    assert len(rows(page_db)) == 4


def test_cli_subprocess_writes_and_repeats_without_changes(page_db, synthetic_pdf):
    """Exercise the actual module entry point with public tables in a new throwaway DB.

    No engine monkeypatch or SQL translation in the subprocess. CREATE/DROP is
    restricted to a randomly named database on the already verified test server.
    """
    url = checked_test_url(os.environ.get("DOCUMENT_PAGES_TEST_URL"))
    database = "auditflow_pages_cli_test_" + uuid.uuid4().hex
    with page_db.connect().execution_options(isolation_level="AUTOCOMMIT") as admin:
        admin.exec_driver_sql(f'CREATE DATABASE "{database}"')
    cli_engine = create_engine(url.set(database=database), hide_parameters=True)
    path, ref = synthetic_pdf
    try:
        with cli_engine.begin() as conn:
            assert conn.execute(text("SELECT current_database()")).scalar_one() == database
            Document.__table__.create(conn)
            DocumentPage.__table__.create(conn)
            conn.execute(text(
                "INSERT INTO public.documents (id,doc_key,document_number,version,sha256,file_name,title,"
                "document_type,approval_status,owner_department,disclosure_class,raw_metadata) "
                "VALUES (:id,'CLI-001','CLI-001',:version,:sha,:name,'synthetic','SOP','APPROVED',"
                "'QA','AUDIT_DISCLOSABLE','{}')"
            ), {"id": ref.document_id, "version": ref.version, "sha": ref.sha256, "name": path.name})
        command = [sys.executable, "-m", "scripts.ingest_document_pages", "--database-url-env", "PAGES_CLI_TEST_URL",
                   "--database-name", database, "--storage-dir", str(path.parent),
                   "--document-id", str(ref.document_id), "--version", ref.version, "--sha256", ref.sha256]
        env = {**os.environ, "PAGES_CLI_TEST_URL": url.set(database=database).render_as_string(hide_password=False)}
        backend = Path(__file__).resolve().parents[2] / "backend"
        for status in ("written", "unchanged"):
            result = subprocess.run(command, cwd=backend, env=env, capture_output=True, text=True, timeout=20)
            assert result.returncode == 0, result.stderr
            report = json.loads(result.stdout)
            assert report["status"] == status and report["pages"] == 4
            assert report["document_id"] == str(ref.document_id) and report["sha256"] == ref.sha256
            if status == "written":
                saved = rows(cli_engine)
            else:
                assert rows(cli_engine) == saved
        # Wrong expected DB is rejected by the real CLI without changing stored pages.
        wrong = command.copy()
        wrong[wrong.index("--database-name") + 1] = "wrong_database"
        result = subprocess.run(wrong, cwd=backend, env=env, capture_output=True, text=True, timeout=20)
        assert result.returncode != 0 and "IngestionError" in result.stderr
        assert rows(cli_engine) == saved
    finally:
        cli_engine.dispose()
        with page_db.connect().execution_options(isolation_level="AUTOCOMMIT") as admin:
            admin.exec_driver_sql(f'DROP DATABASE "{database}"')
