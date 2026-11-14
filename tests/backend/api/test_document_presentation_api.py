"""Front Room 문서 제시 API (GET /api/v1/document-presentations/{id}/file, contracts §5-G) 테스트."""

import hashlib
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document, EvidenceSelection
from app.governance.audit_trail import ActorContext
from app.governance.file_access import FILES_DIR_ENV
from app.governance.release_gate import DocRef, approve_release, revoke_release_approval
from app.main import API_PREFIX, create_app
from support_people import test_assignment, test_auditor

PRESENTER = {"X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION"}
QA = ActorContext("qa-1", "QA", "QA")
PDF = b"%PDF-1.4\n% presentation test\n%%EOF\n"
SHA = hashlib.sha256(PDF).hexdigest()


@pytest.fixture
def world(migrated_db, api_people, tmp_path, monkeypatch):
    monkeypatch.setenv(FILES_DIR_ENV, str(tmp_path))
    (tmp_path / "vr.pdf").write_bytes(PDF)
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="t", audit_date="2026-11-05")
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="요청")
        s.add(req)
        s.flush()
        item = ActionItem(audit_session_id=sess.id, audit_request_id=req.id, title="VR", source="LLM", status="AUDIT_READY", **test_assignment(s))
        s.add(item)
        s.flush()
        docs = {}
        for key, cls in [("open", "AUDIT_DISCLOSABLE"), ("restricted", "RESTRICTED"), ("other", "AUDIT_DISCLOSABLE")]:
            doc_id = uuid.uuid4()
            s.add(Document(
                id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
                sha256=SHA, title="VR", document_type="Validation", approval_status="APPROVED", file_name="vr.pdf",
                effective_from=date(2025, 8, 1), owner_department="QA", disclosure_class=cls, raw_metadata={},
            ))  # fmt: skip
            s.flush()
            docs[key] = doc_id
            if key != "other":  # 'other'는 이 Action Item에 제출되지 않은 문서
                s.add(EvidenceSelection(
                    action_item_id=item.id, document_id=doc_id, document_version="v1.0", document_sha256=SHA,
                    status="SUBMITTED", selected_by="val-1",
                ))  # fmt: skip
        ids = (sess.id, item.id)
    return TestClient(create_app(), raise_server_exceptions=False), migrated_db, ids, docs, tmp_path


def _approve(engine, sid, doc_id) -> uuid.UUID:
    with Session(engine) as s, s.begin():
        return approve_release(s, audit_session_id=sid, document=DocRef(doc_id, "v1.0", SHA), actor=QA).id


def _get(client, sid, item, doc_id, headers=PRESENTER, version="v1.0", sha=SHA):
    return client.get(
        f"{API_PREFIX}/document-presentations/{doc_id}/file",
        params={"audit_session_id": str(sid), "action_item_id": str(item), "version": version, "sha256": sha},
        headers=headers,
    )


def _events(engine, event_type):
    with Session(engine) as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type)))


def _blocked(r, reason):
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCESS_DENIED", r.text
    assert r.json()["error"]["details"] == {"reason": reason}
    assert PDF not in r.content


def test_approved_submitted_document_is_presented_and_recorded(world):
    client, engine, (sid, item), docs, _ = world
    _approve(engine, sid, docs["open"])
    r = _get(client, sid, item, docs["open"])
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"
    [e] = _events(engine, "DOCUMENT_PRESENTED")
    assert (e.actor_id, e.audit_session_id, e.entity_id) == ("val-1", sid, str(docs["open"]))
    assert e.payload["presented_by"] == "val-1" and e.payload["action_item_id"] == str(item)
    assert e.payload["document"] == {"document_id": str(docs["open"]), "version": "v1.0", "sha256": SHA}
    assert len(_events(engine, "RELEASE_GATE_EVALUATED")) == 1


def test_gate_is_rechecked_every_request_and_revoked_approval_blocks_presentation(world):
    """2026-11-14(ADR-015 대체): 제시도 QA 공개 승인을 봄 — 승인을 무효화하면 다음 제시부터 막힘. 판정은 매번 다시 (재사용 없음)."""
    client, engine, (sid, item), docs, _ = world
    approval_id = _approve(engine, sid, docs["open"])
    assert _get(client, sid, item, docs["open"]).status_code == 200
    with Session(engine) as s, s.begin():
        revoke_release_approval(s, approval_id, actor=QA, reason="재검토")
    _blocked(_get(client, sid, item, docs["open"]), "APPROVAL_REVOKED")
    gates = _events(engine, "RELEASE_GATE_EVALUATED")
    assert len(gates) == 2 and all(g.payload["approval_checked"] is True for g in gates)
    assert len(_events(engine, "DOCUMENT_PRESENTED")) == 1


def test_audit_ready_document_without_qa_approval_is_not_presented(world):
    """2026-11-14(ADR-015 대체, 유수환 결정): 책임자 승인(AUDIT_READY)만으로는 제시 안 됨 — QA 승인(공개 승인) 뒤에만 (QA 승인 → 일정 → Front Room)."""
    client, engine, (sid, item), docs, _ = world  # AUDIT_READY, 공개 승인 없음
    _blocked(_get(client, sid, item, docs["open"]), "NOT_APPROVED")
    [denied] = _events(engine, "ACCESS_DENIED")
    assert denied.payload["reason"] == "NOT_APPROVED"
    assert _events(engine, "DOCUMENT_PRESENTED") == []
    _approve(engine, sid, docs["open"])
    assert _get(client, sid, item, docs["open"]).status_code == 200


def test_restricted_document_is_blocked_by_gate_acl_even_if_approved(world):
    client, engine, (sid, item), docs, _ = world
    _blocked(_get(client, sid, item, docs["restricted"]), "ACL_DENIED")  # 공개 등급(제한 공개)은 승인 없이도 그대로 막힘
    _approve(engine, sid, docs["restricted"])
    _blocked(_get(client, sid, item, docs["restricted"]), "ACL_DENIED")


def test_document_not_submitted_for_this_item_is_blocked_before_gate(world):
    client, engine, (sid, item), docs, _ = world
    _approve(engine, sid, docs["other"])  # 승인돼 있어도 이 Action Item의 제출 증빙이 아니면 제시 불가
    _blocked(_get(client, sid, item, docs["other"]), "NOT_SUBMITTED_EVIDENCE")
    assert _events(engine, "RELEASE_GATE_EVALUATED") == []


def test_stale_docref_is_not_presented(world):
    client, engine, (sid, item), docs, _ = world
    _approve(engine, sid, docs["open"])
    _blocked(_get(client, sid, item, docs["open"], version="v2.0"), "NOT_SUBMITTED_EVIDENCE")  # 제출된 DocRef와 다름


def test_tampered_file_is_blocked_by_gate(world):
    client, engine, (sid, item), docs, files = world
    _approve(engine, sid, docs["open"])
    (files / "vr.pdf").write_bytes(PDF + b"tampered")
    _blocked(_get(client, sid, item, docs["open"]), "HASH_MISMATCH")
    assert _events(engine, "DOCUMENT_PRESENTED") == []


@pytest.mark.parametrize("status", ["ASSIGNED", "COLLECTING", "QA_REVIEW"])
def test_only_audit_ready_items_can_be_presented(world, status):
    client, engine, (sid, item), docs, _ = world
    _approve(engine, sid, docs["open"])
    with Session(engine) as s, s.begin():
        s.get(ActionItem, item).status = status
    r = _get(client, sid, item, docs["open"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


def test_wrong_session_unknown_item_and_missing_headers(world):
    client, engine, (sid, item), docs, _ = world
    other_session = uuid.uuid4()
    assert _get(client, other_session, item, docs["open"]).status_code == 422
    assert _get(client, sid, uuid.uuid4(), docs["open"]).status_code == 404
    assert _get(client, sid, item, docs["open"], headers={}).status_code == 403


def test_files_dir_not_configured_is_503(world, monkeypatch):
    client, engine, (sid, item), docs, _ = world
    _approve(engine, sid, docs["open"])
    monkeypatch.delenv(FILES_DIR_ENV)
    r = _get(client, sid, item, docs["open"])
    assert r.status_code == 503 and r.json()["error"]["details"] == {"reason": "FILE_STORE_NOT_CONFIGURED"}


def test_admin_cannot_present_even_approved_documents(world):
    # ADMIN은 문서 권한 없음 (유수환 요청) — Release Gate를 통과할 문서여도 조회 전에 403
    client, engine, (sid, item), docs, _ = world
    _approve(engine, sid, docs["open"])
    r = _get(client, sid, item, docs["open"], headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"})
    assert r.status_code == 403 and r.json()["error"]["details"] == {"reason": "NO_DOCUMENT_ACCESS"}
    assert _events(engine, "DOCUMENT_PRESENTED") == [] and PDF not in r.content
