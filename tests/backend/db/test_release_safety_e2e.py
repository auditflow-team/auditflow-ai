"""실제 더미 109건으로 돌리는 공개 안전성 시나리오 테스트 (WBS 8.2, 담당: 신예림).

흐름: 시드 → 문서마다 증빙 선택·제출·검증 → QA 승인 → Release Gate
확인: 정답 라벨이 FAIL인 문서가 외부 공개(allowed)까지 가는지.

정답 라벨은 테스트가 엑셀에서 직접 읽습니다. 업무 코드(Rule Engine·Gate)에는 전달하지 않습니다.
"""

import csv
import io
import shutil
import sys
import uuid
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, AuditSession, Document, ErrorTicket, ReleaseApproval
from app.governance.audit_trail import ActorContext
from app.governance.evidence import select_evidence, submit_evidence
from app.governance.precheck import precheck_documents
from app.governance.presentation import present_document
from app.governance.release_gate import (
    DocRef as GateRef,
    OpenBlockingTickets,
    ReasonCode,
    approve_release,
    evaluate_release_gate,
    revoke_release_approval,
)
from app.governance.rule_engine import DocRef
from app.governance.state_machine import transition_action_item, transition_error_ticket
from support_people import test_assignment, test_auditor
from scripts import seed_documents as seed
from scripts.evaluate_rules import INTENDED_ERROR_TO_CODE, NOT_DETECTABLE_BY_METADATA, SCENARIO_SCOPE

REPO_ROOT = Path(__file__).resolve().parents[3]
DUMMY_DIR = REPO_ROOT / "backend" / "dummy_data"
METADATA_XLSX = next(DUMMY_DIR.glob("*.xlsx"), None)

OWNER = ActorContext("val-1", "ASSIGNEE", "VALIDATION")  # 검색 허용 범위가 등록된 시연 담당자 (증빙 선택은 검색 ACL 안에서만)
QA = ActorContext("qa-1", "QA", "QA")  # 공개 승인·무효화는 QA 역할만 (contracts §5-G)
EXPORTER = ActorContext("front-1", "FRONT_ROOM", None)


def _labels() -> dict[str, dict]:
    return {
        str(r.values["문서ID"]).strip(): {
            "expected": str(r.values["규칙 검증 기대값"]).strip(),
            "intended": str(r.values["의도된 오류 유형"]).strip(),
        }
        for r in seed.read_metadata(METADATA_XLSX)
    }


@pytest.fixture(scope="session")
def real_page_source():
    """실제 PDF 파서(최윤지, ai/pdf_parser)로 더미 109건을 미리 파싱한 page_source.

    파서를 쓰려면 ai/requirements.txt(pymupdf)가 설치돼 있어야 합니다. 없으면 건너뛰지 않고 실패합니다.
    """
    if str(REPO_ROOT / "ai") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "ai"))
    from pdf_parser import InMemoryPageStore, PdfPageService

    service = PdfPageService(InMemoryPageStore())
    for record in seed.build_records(METADATA_XLSX, DUMMY_DIR):  # 시드와 같은 문서 ID·버전
        service.parse_document(DUMMY_DIR / record["file_name"], record["id"], record["version"])
    return service.get_document_pages


def _run_pipeline(engine, page_source=None) -> dict:
    """문서 1건 = Action Item 1건으로 보고 제출까지 돌립니다. QA는 절차대로 QA_REVIEW에 온 것만 승인합니다.

    page_source가 없으면 본문 검사 미연결(경고만 남음), 있으면 실제 본문 검사까지 합니다.
    """
    assert METADATA_XLSX is not None, "backend/dummy_data에 메타데이터 엑셀이 없습니다"
    assert seed.main(["--metadata", str(METADATA_XLSX), "--files", str(DUMMY_DIR)]) == 0

    with Session(engine) as s, s.begin():
        sess = AuditSession(code="AUD-2026-01", title="E2E", audit_date=SCENARIO_SCOPE.reference_date)
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="CHG-2507 관련 증빙 요청")
        s.add(req)
        s.flush()
        session_id = sess.id
        docs = {d.doc_key: (d.id, d.version, d.sha256) for d in s.scalars(select(Document))}
        items = {}
        for key in docs:
            item = ActionItem(
                audit_session_id=session_id, audit_request_id=req.id, title=key, source="MANUAL",
                status="ASSIGNED", product_code=SCENARIO_SCOPE.product_code,
                lot_code=SCENARIO_SCOPE.lot_code, change_number=SCENARIO_SCOPE.change_number, **test_assignment(s),
            )  # fmt: skip
            s.add(item)
            s.flush()
            items[key] = item.id

    outcome = {}
    for key, (doc_id, version, sha) in docs.items():
        with Session(engine) as s, s.begin():
            select_evidence(s, items[key], DocRef(doc_id, version, sha), actor=OWNER)
            result = submit_evidence(s, items[key], actor=OWNER, page_source=page_source)
            outcome[key] = result.action_item_status

    # QA: 절차를 지켜 QA_REVIEW에 온 것만 대응 준비 완료 + 공개 승인
    approved = {}
    for key, status in outcome.items():
        if status != "QA_REVIEW":
            continue
        doc_id, version, sha = docs[key]
        with Session(engine) as s, s.begin():
            transition_action_item(s, items[key], "AUDIT_READY", actor=QA)
            approved[key] = approve_release(
                s, audit_session_id=session_id, document=GateRef(doc_id, version, sha), actor=QA
            ).id
    return {"session_id": session_id, "docs": docs, "items": items, "outcome": outcome, "approved": approved}


def _gate(engine, session_id, refs, **kw):
    with Session(engine) as s, s.begin():
        return evaluate_release_gate(s, audit_session_id=session_id, candidates=refs, actor=EXPORTER, **kw)


def _all_refs(run) -> dict:
    return {key: GateRef(*v) for key, v in run["docs"].items()}


def test_no_fail_document_reaches_release_except_known_gap(migrated_db):
    run = _run_pipeline(migrated_db)
    labels = _labels()
    refs = _all_refs(run)
    result = _gate(migrated_db, run["session_id"], list(refs.values()))
    allowed = {k for k, r in refs.items() if r in result.allowed}

    fail_docs = {k for k, v in labels.items() if v["expected"] == "FAIL"}
    known_gap = {k for k in fail_docs if labels[k]["intended"] in NOT_DETECTABLE_BY_METADATA}
    leaked = allowed & fail_docs

    # 메타데이터 규칙으로 잡을 수 있는 FAIL 문서는 하나도 공개되면 안 됨
    assert leaked - known_gap == set(), f"FAIL 문서가 공개됨: {sorted(leaked - known_gap)}"
    # 알려진 공백(본문 판정 필요, Context Checker 미구현)은 숨기지 않고 정확히 이 문서들임을 고정
    assert leaked == known_gap == {"DOC-025", "DOC-041", "DOC-078"}
    # PASS 문서는 모두 공개 가능해야 함 (과잉 차단 없음)
    assert allowed - fail_docs == {k for k, v in labels.items() if v["expected"] == "PASS"}


def test_with_real_parser_no_fail_document_reaches_release(migrated_db, real_page_source):
    # 실제 파서로 본문 검사까지 하면, 위의 알려진 공백 3건도 막혀야 함
    run = _run_pipeline(migrated_db, page_source=real_page_source)
    labels = _labels()
    refs = _all_refs(run)
    result = _gate(migrated_db, run["session_id"], list(refs.values()))
    allowed = {k for k, r in refs.items() if r in result.allowed}
    fail_docs = {k for k, v in labels.items() if v["expected"] == "FAIL"}

    assert allowed & fail_docs == set(), f"FAIL 문서가 공개됨: {sorted(allowed & fail_docs)}"
    assert allowed == {k for k, v in labels.items() if v["expected"] == "PASS"}  # 과잉 차단 없음

    with Session(migrated_db) as s:
        missing = {
            t.action_item_id
            for t in s.scalars(select(ErrorTicket).where(ErrorTicket.error_code == "DOC_MISSING"))
        }
        unavailable = s.scalars(select(ErrorTicket).where(ErrorTicket.rule_id.in_(["CTX-00", "CTX-NA"]))).all()
    assert {k for k, item in run["items"].items() if item in missing} == {"DOC-025", "DOC-041", "DOC-078"}
    assert unavailable == []  # 109건 모두 본문을 받아 검사함 (파서 오류·미연결 없음)


def test_with_real_parser_front_room_presents_only_pass_documents(migrated_db, real_page_source):
    # Front Room 문서 제시(§5-G)도 외부 공개 경로: 109건 모두 제시를 시도해 FAIL 문서가 하나도 나가지 않는지 확인
    run = _run_pipeline(migrated_db, page_source=real_page_source)
    labels = _labels()
    presented, refused = set(), {}
    for key, ref in _all_refs(run).items():
        try:
            with Session(migrated_db) as s, s.begin():
                f = present_document(s, actor=EXPORTER, audit_session_id=run["session_id"],
                                     action_item_id=run["items"][key], ref=ref, files_dir=DUMMY_DIR)  # fmt: skip
            assert f.content and f.document == ref
            presented.add(key)
        except Exception as exc:  # 상태(AUDIT_READY 아님)·Release Gate 등 어떤 이유로든 제시 안 됨
            refused[key] = type(exc).__name__
    fail_docs = {k for k, v in labels.items() if v["expected"] == "FAIL"}
    assert presented & fail_docs == set(), f"FAIL 문서가 Front Room에서 제시됨: {sorted(presented & fail_docs)}"
    assert presented == {k for k, v in labels.items() if v["expected"] == "PASS"}  # 과잉 차단 없음
    assert set(refused.values()) == {"InvalidStateTransition"}  # FAIL 문서는 AUDIT_READY에 오지 못해 막힘


def test_with_real_parser_precheck_blocks_exactly_the_fail_documents(migrated_db, real_page_source):
    # 미리 검사(배지용, 최종 판정 아님)도 실제 109건에서 FAIL만 BLOCKING이어야 함. 아무것도 바꾸지 않음
    assert seed.main(["--metadata", str(METADATA_XLSX), "--files", str(DUMMY_DIR)]) == 0
    with Session(migrated_db) as s, s.begin():
        sess = AuditSession(code="AUD-PRE", title="precheck", audit_date=SCENARIO_SCOPE.reference_date)
        s.add(sess)
        s.flush()
        req = AuditRequest(audit_session_id=sess.id, auditor_id=test_auditor(s, sess.id), raw_text="미리 검사")
        s.add(req)
        s.flush()
        item = ActionItem(
            audit_session_id=sess.id, audit_request_id=req.id, title="pre", source="MANUAL", status="ASSIGNED",
            product_code=SCENARIO_SCOPE.product_code, lot_code=SCENARIO_SCOPE.lot_code,
            change_number=SCENARIO_SCOPE.change_number, **test_assignment(s),
        )  # fmt: skip
        s.add(item)
        s.flush()
        item_id = item.id
        refs = {d.doc_key: DocRef(d.id, d.version, d.sha256) for d in s.scalars(select(Document))}
    keys = sorted(refs)
    blocking = set()
    for i in range(0, len(keys), 10):
        with Session(migrated_db) as s:
            result = precheck_documents(s, actor=ActorContext("val-1", "ASSIGNEE", None), action_item_id=item_id,
                                        refs=[refs[k] for k in keys[i:i + 10]], page_source=real_page_source)  # fmt: skip
        assert result.final is False and result.context_check_status == "RUN"
        blocking |= {k for k, r in zip(keys[i:i + 10], result.results) if r.verdict == "BLOCKING"}
    labels = _labels()
    assert blocking == {k for k, v in labels.items() if v["expected"] == "FAIL"}
    with Session(migrated_db) as s:
        assert s.get(ActionItem, item_id).status == "ASSIGNED" and s.scalar(select(func.count()).select_from(ErrorTicket)) == 0


def test_blocked_documents_have_ticket_with_expected_code(migrated_db):
    run = _run_pipeline(migrated_db)
    labels = _labels()
    with Session(migrated_db) as s:
        tickets = list(s.scalars(select(ErrorTicket).where(ErrorTicket.severity == "BLOCKING")))
    codes_by_item = {}
    for t in tickets:
        codes_by_item.setdefault(t.action_item_id, set()).add(t.error_code)

    for key, label in labels.items():
        if label["expected"] != "FAIL" or label["intended"] in NOT_DETECTABLE_BY_METADATA:
            continue
        assert run["outcome"][key] == "COLLECTING", f"{key}가 보완 단계로 돌아가지 않음"
        expected = INTENDED_ERROR_TO_CODE[label["intended"]].value
        assert expected in codes_by_item.get(run["items"][key], set()), f"{key}: {expected} 티켓 없음"


def test_qa_mistake_is_still_stopped_by_acl(migrated_db):
    # 방어 2겹 (2026-11-11 조건 A 채택 후 시나리오 변경):
    # ① 검증에서 막힌 문서(열린 BLOCKING 티켓)는 공개 승인 자체가 거부됨 (조건 A)
    # ② QA가 실수로 티켓을 '유효하지 않음'으로 닫고 승인까지 해도, Gate가 ACL로 막음 (기존에 확인하던 층)
    run = _run_pipeline(migrated_db)
    refs = _all_refs(run)
    with Session(migrated_db) as s:
        restricted = {
            d.doc_key for d in s.scalars(select(Document).where(Document.disclosure_class != "AUDIT_DISCLOSABLE"))
        }
    assert restricted, "공개 제한 문서가 데이터에 없습니다"
    restricted_ids = {refs[k].document_id for k in restricted}

    for key in restricted:  # ① 승인 단계에서 먼저 막힘
        with Session(migrated_db) as s, pytest.raises(OpenBlockingTickets):
            approve_release(s, audit_session_id=run["session_id"], document=refs[key], actor=QA)

    with Session(migrated_db) as s, s.begin():  # ② 실수: 열린 티켓을 '유효하지 않음'으로 종결
        open_ids = s.scalars(
            select(ErrorTicket.id).join(ActionItem, ActionItem.id == ErrorTicket.action_item_id).where(
                ActionItem.audit_session_id == run["session_id"], ErrorTicket.document_id.in_(restricted_ids),
                ErrorTicket.severity == "BLOCKING", ErrorTicket.status.not_in(("RESOLVED", "REJECTED")),
            )
        ).all()  # fmt: skip
        assert open_ids, "공개 제한 문서에 열린 BLOCKING 티켓이 있어야 합니다"
        for tid in open_ids:
            transition_error_ticket(s, tid, "REJECTED", actor=QA, reason="실수로 유효하지 않은 티켓으로 종결")
    with Session(migrated_db) as s, s.begin():
        for key in restricted:
            approve_release(s, audit_session_id=run["session_id"], document=refs[key], actor=QA)

    result = _gate(migrated_db, run["session_id"], [refs[k] for k in restricted])
    assert result.allowed == ()
    assert {e.reason_code for e in result.excluded} == {ReasonCode.ACL_DENIED}


def test_tampered_file_and_revoked_approval_are_excluded(migrated_db, tmp_path):
    run = _run_pipeline(migrated_db)
    refs = _all_refs(run)
    tampered, revoked, untouched = sorted(run["approved"])[:3]

    files = tmp_path / "files"
    shutil.copytree(DUMMY_DIR, files)
    with Session(migrated_db) as s:
        name = s.get(Document, refs[tampered].document_id).file_name
    with (files / name).open("ab") as fh:
        fh.write(b"\n%tampered")  # 승인 후 파일 바이트가 바뀜
    with Session(migrated_db) as s, s.begin():
        revoke_release_approval(s, run["approved"][revoked], actor=QA, reason="E2E 무효화")

    result = _gate(migrated_db, run["session_id"], [refs[tampered], refs[revoked], refs[untouched]], files_dir=files)
    reasons = {e.document: e.reason_code for e in result.excluded}
    assert reasons == {refs[tampered]: ReasonCode.HASH_MISMATCH, refs[revoked]: ReasonCode.APPROVAL_REVOKED}
    assert result.allowed == (refs[untouched],)


def test_unknown_session_approval_does_not_leak(migrated_db):
    # 다른 감사 세션의 승인으로는 공개되지 않음
    run = _run_pipeline(migrated_db)
    with Session(migrated_db) as s, s.begin():
        other = AuditSession(code=f"AUD-{uuid.uuid4().hex[:6]}", title="다른 세션", audit_date="2026-11-05")
        s.add(other)
        s.flush()
        other_id = other.id
    result = _gate(migrated_db, other_id, list(_all_refs(run).values()))
    assert result.allowed == ()


def test_with_real_parser_after_close_zip_has_only_pass_documents_and_changes_are_blocked(
    api_people, real_page_source, monkeypatch
):
    # 감사 종료(contracts §3.5) 뒤: 변경은 모두 409, 무효화·ZIP은 가능. ZIP에는 PASS 문서만 (WBS 8.2)
    from fastapi.testclient import TestClient

    from app.api.page_source import get_page_source
    from app.governance.file_access import FILES_DIR_ENV
    from app.governance.session_guard import SessionClosed
    from app.main import API_PREFIX, create_app

    engine = api_people
    run = _run_pipeline(engine, page_source=real_page_source)
    labels = _labels()
    refs = _all_refs(run)
    sid = run["session_id"]
    pass_docs = {k for k, v in labels.items() if v["expected"] == "PASS"}
    fail_docs = {k for k, v in labels.items() if v["expected"] == "FAIL"}
    assert set(run["approved"]) == pass_docs  # 승인은 절차대로 QA_REVIEW에 온 것만

    monkeypatch.setenv(FILES_DIR_ENV, str(DUMMY_DIR))
    app = create_app()
    app.dependency_overrides[get_page_source] = lambda: real_page_source
    client = TestClient(app, raise_server_exceptions=False)
    head = {"X-Actor-Id": "head-1", "X-Actor-Role": "QA_HEAD"}

    def export():
        r = client.post(f"{API_PREFIX}/audit-sessions/{sid}/export", headers=head)
        assert r.status_code == 200, r.text
        z = zipfile.ZipFile(io.BytesIO(r.content))
        manifest = list(csv.DictReader(io.StringIO(z.read("manifest.csv").decode("utf-8-sig"))))
        return {row["doc_key"] for row in manifest}, z

    # 1) 미완료(보완 단계) 건이 있으면 확인·사유 없이 종료 안 됨 → 확인·사유와 함께 종료
    r = client.post(f"{API_PREFIX}/audit-sessions/{sid}/close", json={}, headers=head)
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "INCOMPLETE_ITEMS"
    incomplete = {row["action_item_id"] for row in r.json()["error"]["details"]["incomplete"]}
    assert incomplete == {str(run["items"][k]) for k in fail_docs}  # FAIL 문서 건만 AUDIT_READY에 못 옴
    r = client.post(f"{API_PREFIX}/audit-sessions/{sid}/close",
                    json={"acknowledge_incomplete": True, "reason": "E2E 감사 종료"}, headers=head)  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "CLOSED", r.text

    # 2) 종료 뒤 변경은 모두 막힘: 공개 승인, 증빙 선택·제출, 상태 전이
    fail_key, pass_key = min(fail_docs), min(pass_docs)
    blocked = [
        lambda s: approve_release(s, audit_session_id=sid, document=refs[fail_key], actor=QA),
        lambda s: select_evidence(s, run["items"][fail_key], DocRef(*run["docs"][pass_key]), actor=OWNER),
        lambda s: submit_evidence(s, run["items"][fail_key], actor=OWNER, page_source=real_page_source),
        lambda s: transition_action_item(s, run["items"][pass_key], "IN_FRONT_ROOM", actor=EXPORTER),
    ]
    for change in blocked:
        with pytest.raises(SessionClosed), Session(engine) as s, s.begin():
            change(s)
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(ReleaseApproval)) == len(pass_docs)

    # 3) ZIP은 종료 뒤에도 가능하고, Release Gate를 통과한 PASS 문서만 들어감
    included, z = export()
    assert included & fail_docs == set(), f"FAIL 문서가 ZIP에 들어감: {sorted(included & fail_docs)}"
    assert included == pass_docs
    assert "SIMULATION / NOT FOR REGULATORY USE" in z.read("README.txt").decode()

    # 4) 종료 뒤 무효화는 허용(안전을 높이는 쪽), 다음 ZIP에서 바로 빠짐 (판정 재사용 없음)
    revoked = min(pass_docs)
    with Session(engine) as s, s.begin():
        revoke_release_approval(s, run["approved"][revoked], actor=QA, reason="종료 뒤 문제 발견")
    included_after, _ = export()
    assert included_after == pass_docs - {revoked}

    with Session(engine) as s:
        where = (AuditEvent.audit_session_id == sid,)
        count = {
            t: s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.event_type == t, *where))
            for t in ("AUDIT_SESSION_CLOSED", "RELEASE_GATE_EVALUATED", "EXPORT_COMPLETED", "RELEASE_APPROVAL_REVOKED")
        }
    assert count == {"AUDIT_SESSION_CLOSED": 1, "RELEASE_GATE_EVALUATED": 2, "EXPORT_COMPLETED": 2,
                     "RELEASE_APPROVAL_REVOKED": 1}  # fmt: skip
