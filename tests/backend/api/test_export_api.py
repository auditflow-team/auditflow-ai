"""ZIP Export API (POST /api/v1/audit-sessions/{id}/export, contracts §5-C·§7) 테스트 (담당: 유수환)."""

import csv
import hashlib
import io
import uuid
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document, EvidenceSelection
from app.export import service
from app.governance.audit_session import close_audit_session
from app.governance.audit_trail import ActorContext
from app.governance.file_access import FILES_DIR_ENV
from app.governance.release_gate import DocRef, HashMismatch, approve_release, revoke_release_approval
from app.main import API_PREFIX, create_app
from support_people import test_assignment, test_auditor

HEAD = {"X-Actor-Id": "head-1", "X-Actor-Role": "QA_HEAD"}
QA = ActorContext("qa-1", "QA", "QA")
PDF = b"%PDF-1.4\n% export test\n%%EOF\n"
SHA = hashlib.sha256(PDF).hexdigest()


@pytest.fixture
def world(migrated_db, api_people, tmp_path, monkeypatch):
    """A-01 1건 + 문서 4개
    - open: 공개 가능, A-01에 같은 DocRef로 제출
    - restricted: RESTRICTED (승인돼도 Gate ACL에서 빠짐), A-01에 제출
    - unlinked: 공개 가능, 어느 건에도 제출 안 됨
    - old_version: 공개 가능, A-01에는 다른 버전(v0.9)으로 제출 → 연결로 보지 않음
    """
    monkeypatch.setenv(FILES_DIR_ENV, str(tmp_path))
    (tmp_path / "vr.pdf").write_bytes(PDF)
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="Validation Report", source="LLM",
                          status="AUDIT_READY", display_no="Z-01", **test_assignment(s))  # fmt: skip
        s.add(item)
        s.flush()
        docs = {}
        for key, cls, submitted_version in [("open", "AUDIT_DISCLOSABLE", "v1.0"), ("restricted", "RESTRICTED", "v1.0"),
                                            ("unlinked", "AUDIT_DISCLOSABLE", None), ("old_version", "AUDIT_DISCLOSABLE", "v0.9")]:  # fmt: skip
            doc_id = uuid.uuid4()
            s.add(Document(
                id=doc_id, doc_key=f"DOC-{key}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
                sha256=SHA, title=f"VR {key}", document_type="Validation", approval_status="APPROVED", file_name="vr.pdf",
                effective_from=date(2025, 8, 1), owner_department="QA", disclosure_class=cls, raw_metadata={},
            ))  # fmt: skip
            s.flush()
            docs[key] = doc_id
            if submitted_version:
                s.add(EvidenceSelection(
                    action_item_id=item.id, document_id=doc_id, document_version=submitted_version, document_sha256=SHA,
                    status="SUBMITTED", selected_by="val-1",
                ))  # fmt: skip
        ids = (sess.id, item.id)
    return TestClient(create_app(), raise_server_exceptions=False), migrated_db, ids, docs, tmp_path


def _approve(engine, sid, doc_id) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        return approve_release(s, audit_session_id=sid, document=DocRef(doc_id, "v1.0", SHA), actor=QA).id


def _export(client, sid, headers=HEAD):
    return client.post(f"{API_PREFIX}/audit-sessions/{sid}/export", headers=headers)


def _events(engine, event_type):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type)))


def _zip(r) -> zipfile.ZipFile:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    return zipfile.ZipFile(io.BytesIO(r.content))


def test_only_gate_allowed_documents_are_in_zip_grouped_by_submitted_item(world):
    client, engine, (sid, item), docs, _ = world
    for key in docs:
        _approve(engine, sid, docs[key])
    z = _zip(_export(client, sid))
    files = sorted(n for n in z.namelist() if n not in ("README.txt", "manifest.csv"))
    # restricted는 Gate ACL에서 빠짐 → 이름도 없음. unlinked·old_version(다른 버전 제출)은 기타/에
    assert files == ["Z-01_Validation Report/vr.pdf", "기타/DOC-unlinked_vr.pdf", "기타/vr.pdf"]
    manifest = list(csv.DictReader(io.StringIO(z.read("manifest.csv").decode("utf-8-sig"))))
    assert {r["doc_key"] for r in manifest} == {"DOC-open", "DOC-unlinked", "DOC-old_version"}
    assert "DOC-restricted" not in z.read("README.txt").decode() + z.read("manifest.csv").decode("utf-8-sig")
    assert all(z.read(n) == PDF for n in files)
    assert "SIMULATION / NOT FOR REGULATORY USE" in z.read("README.txt").decode()

    [gate] = _events(engine, "RELEASE_GATE_EVALUATED")  # 판정·제외 사유는 Gate가 남김
    assert [e["reason_code"] for e in gate.payload["excluded"]] == ["ACL_DENIED"]
    [done] = _events(engine, "EXPORT_COMPLETED")
    assert (done.actor_id, done.audit_session_id) == ("head-1", sid)
    assert {d["document_id"] for d in done.payload["included"]} == {str(docs[k]) for k in ("open", "unlinked", "old_version")}
    linked = [p for p in done.payload["placements"] if p["action_item_id"] == str(item)]
    assert [p["document_id"] for p in linked] == [str(docs["open"])]
    assert len(done.payload["zip_sha256"]) == 64 and done.payload["file_name"].endswith("KST.zip")


def test_gate_runs_every_request_so_revoked_document_leaves_next_zip(world):
    client, engine, (sid, _), docs, _ = world
    approval = _approve(engine, sid, docs["open"])
    _approve(engine, sid, docs["unlinked"])
    assert "Z-01_Validation Report/vr.pdf" in _zip(_export(client, sid)).namelist()
    with Session(engine) as s, s.begin():
        revoke_release_approval(s, approval, actor=QA, reason="재검토")
    names = _zip(_export(client, sid)).namelist()
    assert "Z-01_Validation Report/vr.pdf" not in names and "기타/vr.pdf" in names
    assert len(_events(engine, "RELEASE_GATE_EVALUATED")) == 2  # 판정을 재사용하지 않음
    assert len(_events(engine, "EXPORT_COMPLETED")) == 2


def test_nothing_to_export_is_409_and_blocked_event_is_kept(world):
    client, engine, (sid, _), docs, _ = world
    _approve(engine, sid, docs["restricted"])  # 승인은 있지만 Gate에서 모두 빠짐
    r = _export(client, sid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOTHING_TO_EXPORT"
    [blocked] = _events(engine, "EXPORT_BLOCKED")  # 예외 응답이어도 기록이 남음
    assert blocked.payload["reason"] == "NOTHING_TO_EXPORT" and blocked.payload["excluded_count"] == 1
    assert len(_events(engine, "RELEASE_GATE_EVALUATED")) == 1
    assert _events(engine, "EXPORT_COMPLETED") == []


def test_audit_ready_without_release_approval_exports_nothing(world):
    client, engine, (sid, _), _, _ = world  # Action Item은 AUDIT_READY지만 공개 승인 없음
    assert _export(client, sid).json()["error"]["code"] == "NOTHING_TO_EXPORT"


def test_tampered_file_is_excluded_by_gate(world):
    client, engine, (sid, _), docs, files = world
    _approve(engine, sid, docs["open"])
    (files / "vr.pdf").write_bytes(PDF + b"tampered")
    r = _export(client, sid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOTHING_TO_EXPORT"
    assert PDF not in r.content


def test_file_changed_after_gate_stops_whole_export(world, monkeypatch):
    client, engine, (sid, _), docs, _ = world
    _approve(engine, sid, docs["open"])

    def changed(*_a, **_k):
        raise HashMismatch("바뀜")

    monkeypatch.setattr(service, "read_verified_bytes", changed)  # Gate 확인과 읽기 사이에 파일이 바뀐 상황
    r = _export(client, sid)
    assert r.status_code == 409 and r.json()["error"]["details"] == {"reason": "FILE_CHANGED_AFTER_GATE"}
    [blocked] = _events(engine, "EXPORT_BLOCKED")
    assert blocked.payload["reason"] == "FILE_CHANGED_AFTER_GATE"
    assert _events(engine, "EXPORT_COMPLETED") == []


def test_only_qa_head_can_export(world):
    client, engine, (sid, _), docs, _ = world
    _approve(engine, sid, docs["open"])
    for headers in ({"X-Actor-Id": "qa-1", "X-Actor-Role": "QA"}, {"X-Actor-Id": "head-1", "X-Actor-Role": "QA"}):
        r = _export(client, sid, headers)
        assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "ROLE_NOT_ALLOWED"}
    assert _events(engine, "RELEASE_GATE_EVALUATED") == []  # 역할 확인이 먼저
    assert _export(client, sid, {}).status_code == 403


def test_export_works_after_session_close(world):
    client, engine, (sid, _), docs, _ = world
    _approve(engine, sid, docs["open"])
    with Session(engine) as s, s.begin():
        close_audit_session(s, sid, actor=ActorContext("head-1", "QA_HEAD", "QA"))
    assert "Z-01_Validation Report/vr.pdf" in _zip(_export(client, sid)).namelist()


def test_unknown_session_404_and_files_dir_not_configured_503(world, monkeypatch):
    client, engine, (sid, _), docs, _ = world
    assert _export(client, uuid.uuid4()).status_code == 404
    _approve(engine, sid, docs["open"])
    monkeypatch.delenv(FILES_DIR_ENV)
    r = _export(client, sid)
    assert r.status_code == 503 and r.json()["error"]["details"] == {"reason": "FILE_STORE_NOT_CONFIGURED"}
    assert _events(engine, "EXPORT_COMPLETED") == []


def test_download_headers(world):
    client, engine, (sid, _), docs, _ = world
    _approve(engine, sid, docs["open"])
    r = _export(client, sid)
    assert r.headers["content-disposition"].startswith('attachment; filename="AuditFlow_AUD-')
    assert r.headers["cache-control"] == "no-store" and r.headers["x-export-document-count"] == "1"


def test_item_not_audit_ready_is_not_a_folder_so_document_goes_to_unlinked(world):
    """§7-10 (2026-11-11): 보완·검토 중인 건에 제출된 승인 문서는 그 건의 폴더가 아니라 기타/로.
    11/10 점검에서 COLLECTING인 B-01 폴더에 함정 문서가 들어가 그 건의 답처럼 보였던 경우."""
    client, engine, (sid, item), docs, _ = world
    _approve(engine, sid, docs["open"])
    with Session(engine) as s, s.begin():
        s.get(ActionItem, item).status = "COLLECTING"  # 테스트 준비: 보완 단계로 돌아간 건
    z = _zip(_export(client, sid))
    files = sorted(n for n in z.namelist() if n not in ("README.txt", "manifest.csv"))
    assert files == ["기타/vr.pdf"]  # Gate가 허용한 문서는 빼지 않고 기타/에
    [done] = _events(engine, "EXPORT_COMPLETED")
    assert [p["action_item_id"] for p in done.payload["placements"]] == [None]
