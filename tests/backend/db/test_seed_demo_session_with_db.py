"""시연 감사 세션 시드 테스트 (담당: 유수환)."""

import re
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditSession, Auditor
from scripts.seed_demo_session import DEMO_AUDITORS, DEMO_SESSION_ID, seed_demo_session

FRONT_MOCKS = Path(__file__).resolve().parents[3] / "frontend" / "src" / "mocks" / "index.ts"


def test_session_id_matches_frontend_mock():
    """화면이 쓰는 세션 ID와 같아야 실제 API 모드에서 요청·Action Item이 그 세션에 쌓임."""
    text = FRONT_MOCKS.read_text(encoding="utf-8")
    m = re.search(r'audit_session_id:\s*"([0-9a-f-]{36})"', text)
    assert m and m.group(1) == str(DEMO_SESSION_ID)


def test_auditor_ids_match_frontend_mock():
    """화면 MOCK 감사관(A·B)의 auditor_id가 시드와 같아야 실제 API 모드에서 요청 등록이 됨."""
    text = FRONT_MOCKS.read_text(encoding="utf-8")
    for auditor_id, code, _ in DEMO_AUDITORS:
        assert re.search(rf'auditor_id:\s*"{auditor_id}",\s*code:\s*"{code}"', text), code


def test_seed_is_idempotent_and_keeps_status(migrated_db):
    with Session(migrated_db) as s, s.begin():
        assert seed_demo_session(s) == "created"
    with Session(migrated_db) as s, s.begin():
        assert seed_demo_session(s) == "unchanged"
        s.get(AuditSession, DEMO_SESSION_ID).status = "CLOSED"
        s.get(AuditSession, DEMO_SESSION_ID).title = "다른 이름"
    with Session(migrated_db) as s, s.begin():
        assert seed_demo_session(s) == "updated"
    with Session(migrated_db) as s:
        row = s.get(AuditSession, DEMO_SESSION_ID)
        assert (row.title, row.status, str(row.audit_date)) == ("FDA Mock Audit", "CLOSED", "2026-11-05")  # 상태는 그대로
        assert s.scalar(select(func.count()).select_from(AuditSession)) == 1


def test_seed_adds_auditors_a_b_and_keeps_used_numbers(migrated_db):
    with Session(migrated_db) as s, s.begin():
        seed_demo_session(s)
    with Session(migrated_db) as s, s.begin():
        rows = s.scalars(select(Auditor).where(Auditor.audit_session_id == DEMO_SESSION_ID).order_by(Auditor.code)).all()
        assert [(r.code, r.last_seq) for r in rows] == [("A", 0), ("B", 0)]
        rows[0].last_seq = 3  # A-03까지 씀
        rows[1].name = "다른 이름"
    with Session(migrated_db) as s, s.begin():
        assert seed_demo_session(s) == "updated"  # 이름만 되돌림
    with Session(migrated_db) as s, s.begin():
        assert seed_demo_session(s) == "unchanged"
        a, b = (s.get(Auditor, auditor_id) for auditor_id, _, _ in DEMO_AUDITORS)
        assert (a.last_seq, b.name) == (3, "감사관 B")  # 쓴 번호는 그대로
