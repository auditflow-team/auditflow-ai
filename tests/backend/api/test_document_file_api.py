"""문서 파일 내부 열람 API (GET /api/v1/documents/{id}/file) 테스트."""

import hashlib
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document
from app.governance.file_access import FILES_DIR_ENV
from app.main import API_PREFIX, create_app

FULL = {"X-Actor-Id": "demo-user", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION"}
LIMITED = {"X-Actor-Id": "demo-limited", "X-Actor-Role": "ASSIGNEE"}
STRANGER = {"X-Actor-Id": "stranger", "X-Actor-Role": "QA"}
PDF = b"%PDF-1.4\n% test file\n%%EOF\n"


@pytest.fixture
def world(migrated_db, tmp_path, monkeypatch):
    monkeypatch.setenv(FILES_DIR_ENV, str(tmp_path))
    (tmp_path / "vr.pdf").write_bytes(PDF)
    sha = hashlib.sha256(PDF).hexdigest()
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED")
        s.add(item)
        s.flush()
        docs = {}
        for key, cls, file_name in [("open", "AUDIT_DISCLOSABLE", "vr.pdf"), ("restricted", "RESTRICTED", "vr.pdf")]:
            doc_id = uuid.uuid4()
            s.add(Document(
                id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
                sha256=sha, title="VR", document_type="Validation", approval_status="DRAFT", file_name=file_name,
                effective_from=date(2025, 8, 1), owner_department="QA", disclosure_class=cls, raw_metadata={},
            ))  # fmt: skip
            docs[key] = doc_id
        s.flush()
        ids = (sess.id, item.id)
    client = TestClient(create_app(), raise_server_exceptions=False)
    return client, migrated_db, ids, docs, sha, tmp_path


def _get(client, doc_id, item_id, sha, headers, version="v1.0"):
    return client.get(
        f"{API_PREFIX}/documents/{doc_id}/file",
        params={"action_item_id": str(item_id), "version": version, "sha256": sha}, headers=headers,
    )  # fmt: skip


def _events(engine, event_type):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type)))


def test_allowed_view_returns_verified_bytes_and_records_view(world):
    client, engine, (sid, item), docs, sha, _ = world
    r = _get(client, docs["restricted"], item, sha, FULL)  # 내부 열람: 공개 승인·승인 상태와 무관 (DRAFT·제한 공개)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"] == "no-store" and r.headers["content-disposition"].startswith("inline")
    [e] = _events(engine, "DOCUMENT_VIEWED")
    assert (e.actor_id, e.entity_id, e.audit_session_id) == ("demo-user", str(docs["restricted"]), sid)
    assert e.payload["purpose"] == "INTERNAL_VIEW" and e.payload["action_item_id"] == str(item)
    assert e.payload["document"] == {"document_id": str(docs["restricted"]), "version": "v1.0", "sha256": sha}


@pytest.mark.parametrize(("who", "reason"), [("limited", "OUTSIDE_ACL_SCOPE"), ("stranger", "ACTOR_NOT_REGISTERED")])
def test_acl_denial_is_403_and_recorded(world, who, reason):
    client, engine, (_, item), docs, sha, _ = world
    headers = LIMITED if who == "limited" else STRANGER
    r = _get(client, docs["restricted"], item, sha, headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCESS_DENIED"
    assert r.json()["error"]["details"] == {"reason": reason}
    assert PDF not in r.content
    [e] = _events(engine, "ACCESS_DENIED")  # 예외 응답이어도 거부 기록은 남음
    assert e.payload["reason"].startswith(reason) and e.payload["action"] == "DOCUMENT_VIEW"
    assert _events(engine, "DOCUMENT_VIEWED") == []


def test_acl_is_checked_before_version_so_mismatch_is_not_revealed(world):
    client, _, (_, item), docs, sha, _ = world
    r = _get(client, docs["restricted"], item, "0" * 64, LIMITED, version="v9.9")
    assert r.status_code == 403


def test_missing_actor_headers_are_403(world):
    client, _, (_, item), docs, sha, _ = world
    assert _get(client, docs["open"], item, sha, {}).status_code == 403


@pytest.mark.parametrize(
    ("version", "sha_override", "code"),
    [("v2.0", None, "VERSION_MISMATCH"), ("v1.0", "f" * 64, "HASH_MISMATCH")],
)
def test_stale_docref_is_409(world, version, sha_override, code):
    client, engine, (_, item), docs, sha, _ = world
    r = _get(client, docs["open"], item, sha_override or sha, LIMITED, version=version)
    assert r.status_code == 409 and r.json()["error"]["code"] == code
    assert _events(engine, "DOCUMENT_VIEWED") == []


def test_tampered_file_is_409_and_not_served(world):
    client, engine, (_, item), docs, sha, files = world
    (files / "vr.pdf").write_bytes(PDF + b"tampered")
    r = _get(client, docs["open"], item, sha, FULL)
    assert r.status_code == 409 and r.json()["error"]["code"] == "HASH_MISMATCH"
    assert b"tampered" not in r.content and _events(engine, "DOCUMENT_VIEWED") == []


def test_unknown_document_item_or_missing_file_is_404(world):
    client, engine, (_, item), docs, sha, files = world
    assert _get(client, uuid.uuid4(), item, sha, FULL).status_code == 404
    assert _get(client, docs["open"], uuid.uuid4(), sha, FULL).status_code == 404
    (files / "vr.pdf").unlink()
    r = _get(client, docs["open"], item, sha, FULL)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


def test_path_outside_files_dir_is_not_served(world):
    client, engine, (_, item), docs, sha, files = world
    outside = files.parent / f"outside-{uuid.uuid4().hex}.pdf"
    outside.write_bytes(PDF)
    with Session(engine) as s, s.begin():
        s.get(Document, docs["open"]).file_name = f"../{outside.name}"
    assert _get(client, docs["open"], item, sha, FULL).status_code == 404


def test_files_dir_not_configured_is_503(world, monkeypatch):
    client, _, (_, item), docs, sha, _ = world
    monkeypatch.delenv(FILES_DIR_ENV)
    r = _get(client, docs["open"], item, sha, FULL)
    assert r.status_code == 503 and r.json()["error"]["details"] == {"reason": "FILE_STORE_NOT_CONFIGURED"}


def test_bad_query_is_422(world):
    client, _, (_, item), docs, _, _ = world
    assert _get(client, docs["open"], item, "short", FULL).status_code == 422
    r = client.get(f"{API_PREFIX}/documents/{docs['open']}/file", headers=FULL)
    assert r.status_code == 422
