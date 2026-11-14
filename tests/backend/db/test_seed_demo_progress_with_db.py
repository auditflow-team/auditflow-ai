"""시연 준비 스크립트 테스트 (담당: 유수환). 검색 없이 진행한 결과가 화면으로 진행한 것과 같은 상태인지 확인합니다.

실제 합성 문서 109건·PDF로 시드한 뒤 스크립트를 돌리고, 그 다음 단계(일정 배치·ZIP Export)가 그대로 되는지 봅니다.
"""

import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ActionItem, AuditEvent, AuditRequest, Document, EvidenceSelection, ReleaseApproval
from app.db.models.search import DocumentPage
from app.export.service import export_zip
from app.governance.audit_trail import ActorContext
from app.governance import qa_check
from scripts import seed_demo_progress as prep
from scripts.seed_demo_session import DEMO_SESSION_ID, seed_demo_session
from scripts.seed_documents import build_records, upsert_documents

ROOT = Path(__file__).resolve().parents[3]
DUMMY = ROOT / "backend" / "dummy_data"
METADATA = DUMMY / "AuditFlow_AI_문서더미_109건.xlsx"
SCENARIOS = ROOT / "tests" / "e2e" / "scenarios.json"


def test_planned_documents_are_s1_relevant_evidence():
    """고른 문서 = 시나리오 S1의 정답 증빙 (Rule Engine 기대값 PASS)."""
    s1 = next(s for s in json.loads(SCENARIOS.read_text(encoding="utf-8"))["scenarios"] if s["id"] == "S1")
    relevant = {tuple(a["evidence_type_codes"]): set(a["relevant"]) for a in s1["action_items"]}
    for plan in (p for p in prep.PLANS if p.doc_keys):
        assert set(plan.doc_keys) <= relevant[plan.evidence_type_codes], plan.title


@pytest.fixture
def seeded(api_people):
    upsert_documents(build_records(METADATA, DUMMY))
    with Session(api_people) as s, s.begin():
        seed_demo_session(s)
    return api_people


def test_top5_plan_matches_s1_deviation_item():
    """A-03은 S1 AI-03(확인 후 유형 DEVIATION·CAPA)과 같고 증빙 없이 배정까지만."""
    s1 = next(s for s in json.loads(SCENARIOS.read_text(encoding="utf-8"))["scenarios"] if s["id"] == "S1")
    ai03 = next(a for a in s1["action_items"] if a["key"] == "AI-03")
    plan = prep.PLANS[2]
    assert plan.evidence_type_codes == tuple(ai03["confirmed_evidence_type_codes"]) and plan.doc_keys == ()


def test_prepares_a01_audit_ready_released_and_a02_in_review(seeded):
    assert prep.main(["--files", str(DUMMY)]) == 0
    with Session(seeded) as s:
        items = {i.display_no: i for i in s.scalars(select(ActionItem).where(ActionItem.audit_session_id == DEMO_SESSION_ID))}
        assert items["A-01"].status == "AUDIT_READY" and items["A-02"].status == "QA_REVIEW"
        assert items["A-03"].status == "ASSIGNED" and items["A-03"].assignee_id  # Top 5 시연용: 배정까지만
        assert items["A-01"].assignee_id and items["A-01"].reviewer_id  # 배정 규칙으로 정해짐
        sels = s.scalars(select(EvidenceSelection).where(EvidenceSelection.action_item_id.in_([i.id for i in items.values()]))).all()
        assert len(sels) == 4 and all(x.status == "SUBMITTED" and x.attached_manually for x in sels)
        approved = s.scalars(select(Document.doc_key).join(ReleaseApproval, ReleaseApproval.document_id == Document.id)
                             .where(ReleaseApproval.status == "ACTIVE")).all()  # fmt: skip
        assert sorted(approved) == ["DOC-036", "DOC-037"]  # A-02 문서는 시연에서 직접 공개 승인
        assert qa_check.is_qa_approved(s, items["A-01"])  # 일정·제시 바로 시연 가능 (건별 QA 승인 기록, 2026-11-14)
        pages = s.scalar(select(func.count(func.distinct(DocumentPage.document_id))))
        assert pages == 4  # 본문 검사용 페이지
        kinds = set(s.scalars(select(AuditEvent.event_type).where(AuditEvent.audit_session_id == DEMO_SESSION_ID)))
        assert {"AUDIT_REQUEST_CREATED", "DEPARTMENT_ASSIGNED", "EVIDENCE_SUBMITTED", "VALIDATION_RUN",
                "QA_REVIEW_DECIDED", "RELEASE_APPROVED"} <= kinds  # 화면으로 한 것과 같은 기록  # fmt: skip


def test_running_twice_changes_nothing(seeded):
    assert prep.main(["--files", str(DUMMY)]) == 0
    assert prep.main(["--files", str(DUMMY)]) == 0
    with Session(seeded) as s:
        assert s.scalar(select(func.count()).select_from(AuditRequest)) == 1
        assert s.scalar(select(func.count()).select_from(ActionItem)) == 3


def test_next_steps_work_like_ui_progress_zip_export(seeded):
    """준비한 뒤 ZIP Export가 화면으로 진행한 것과 같게 동작 (Release Gate 재판정, A-01 폴더에 2개)."""
    assert prep.main(["--files", str(DUMMY)]) == 0
    with Session(seeded) as s, s.begin():
        result = export_zip(s, audit_session_id=DEMO_SESSION_ID, actor=ActorContext("head-1", "QA_HEAD", "QA"),
                            files_dir=DUMMY, now=datetime(2026, 11, 10, 3, 0, tzinfo=UTC))  # fmt: skip
    names = [n for n in zipfile.ZipFile(io.BytesIO(result.content)).namelist() if n.startswith("A-01_")]
    assert len(names) == 2 and result.document_count == 2


def test_fails_cleanly_without_demo_session(api_people):
    upsert_documents(build_records(METADATA, DUMMY))
    assert prep.main([]) == 1
    with Session(api_people) as s:
        assert s.scalar(select(func.count()).select_from(AuditRequest)) == 0
