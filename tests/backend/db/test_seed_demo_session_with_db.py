"""시연 감사 세션 시드 테스트 (담당: 유수환)."""

import re
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditSession
from scripts.seed_demo_session import DEMO_SESSION_ID, seed_demo_session

FRONT_MOCKS = Path(__file__).resolve().parents[3] / "frontend" / "src" / "mocks" / "index.ts"


def test_session_id_matches_frontend_mock():
    """화면이 쓰는 세션 ID와 같아야 실제 API 모드에서 요청·Action Item이 그 세션에 쌓임."""
    text = FRONT_MOCKS.read_text(encoding="utf-8")
    m = re.search(r'audit_session_id:\s*"([0-9a-f-]{36})"', text)
    assert m and m.group(1) == str(DEMO_SESSION_ID)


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
