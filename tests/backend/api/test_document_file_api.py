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
from support_people import test_assignment, test_auditor

FULL = {"X-Actor-Id": "demo-user", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION"}
LIMITED = {"X-Actor-Id": "demo-limited", "X-Actor-Role": "ASSIGNEE"}
STRANGER = {"X-Actor-Id": "stranger", "X-Actor-Role": "QA"}
PDF = b"%PDF-1.4\n% test file\n%%EOF\n"


@pytest.fixture
def world(migrated_db, api_people, tmp_path, monkeypatch):
    monkeypatch.setenv(FILES_DIR_ENV, str(tmp_path))
    (tmp_path / "vr.pdf").write_bytes(PDF)
    sha = hashlib.sha256(PDF).hexdigest()
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="ASSIGNED", **test_assignment(s))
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


def test_any_staff_member_can_view_restricted_documents_internally(world):
    """2026-11-12: 사람별 열람 권한표 삭제 — 예전 '제한 사용자'도 제한 문서를 내부 열람 (외부 공개는 Release Gate가 따로)."""
    client, engine, (_, item), docs, sha, _ = world
    r = _get(client, docs["restricted"], item, sha, LIMITED)
    assert r.status_code == 200 and r.content == PDF
    assert [e.actor_id for e in _events(engine, "DOCUMENT_VIEWED")] == ["demo-limited"]


@pytest.mark.parametrize(("who", "reason"), [("missing_document", "OUTSIDE_ACL_SCOPE"), ("stranger", "NOT_REGISTERED")])
def test_acl_denial_is_403_and_recorded(world, who, reason):
    client, engine, (_, item), docs, sha, _ = world
    target, headers = (uuid.uuid4(), LIMITED) if who == "missing_document" else (docs["restricted"], STRANGER)
    r = _get(client, target, item, sha, headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCESS_DENIED"
    assert r.json()["error"]["details"] == {"reason": reason}
    assert PDF not in r.content
    [e] = _events(engine, "ACCESS_DENIED")  # 예외 응답이어도 거부 기록은 남음
    assert e.payload["reason"] == reason
    # 미등록 사용자는 공통 확인(get_actor)에서 먼저 막혀 요청 단위로 기록됨, 등록 사용자는 문서 열람 거부로 기록됨
    assert e.entity_type == ("document" if who == "missing_document" else "api_request")
    assert _events(engine, "DOCUMENT_VIEWED") == []


def test_missing_document_is_403_before_version_so_existence_is_not_revealed(world):
    client, _, (_, item), _docs, _sha, _ = world
    r = _get(client, uuid.uuid4(), item, "0" * 64, LIMITED, version="v9.9")
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "OUTSIDE_ACL_SCOPE"}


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


def test_unknown_item_or_missing_file_is_404_but_unknown_document_is_403(world):
    client, engine, (_, item), docs, sha, files = world
    # 없는 문서는 범위 밖 문서와 같은 403 (존재 여부를 알려주지 않음, 최윤지 요청)
    r = _get(client, uuid.uuid4(), item, sha, FULL)
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "OUTSIDE_ACL_SCOPE"}
    assert _get(client, docs["open"], uuid.uuid4(), sha, FULL).status_code == 404  # 권한 있는 사용자에게만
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


def test_unregistered_actor_gets_403_before_any_lookup(world):
    # 권한 없는 사용자는 Action Item·문서가 있든 없든 같은 403 (404로 존재 여부를 알 수 없음)
    client, engine, (_, item), docs, sha, _ = world
    for doc_id, item_id in [(docs["open"], item), (uuid.uuid4(), uuid.uuid4()), (docs["open"], uuid.uuid4())]:
        r = _get(client, doc_id, item_id, sha, STRANGER)
        assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NOT_REGISTERED"}
    assert len(_events(engine, "ACCESS_DENIED")) == 3  # 없는 Action Item이어도 거부 기록은 남음


def test_admin_has_no_document_access(world):
    client, engine, (_, item), docs, sha, _ = world
    r = _get(client, docs["open"], item, sha, {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"})
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NO_DOCUMENT_ACCESS"}
    assert PDF not in r.content
