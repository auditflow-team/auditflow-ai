"""감사 세션 종료 확인 (담당: 신예림, contracts §3.5).

종료(CLOSED)된 감사 세션에서는 바꾸는 요청을 막습니다 → 409 INVALID_STATE_TRANSITION.
다른 담당자 API(Action Item 수정·배정·일정·Front Room 결과)도 이 함수 하나를 씁니다.

동시성: 세션 행을 FOR SHARE로 읽습니다. 종료(close_audit_session)는 같은 행을 FOR UPDATE로 잠그므로,
변경 요청과 종료가 동시에 와도 '종료 확인 뒤 변경'이 종료와 엇갈리지 않습니다 (먼저 잡은 쪽이 끝날 때까지 기다림).
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.db.enums import AuditSessionStatus
from app.db.models import AuditSession


class SessionClosed(Exception):
    """종료된 감사 세션에 대한 변경 요청 → 409 INVALID_STATE_TRANSITION."""

    error_code = "INVALID_STATE_TRANSITION"


def ensure_session_open(session: Session, audit_session_id: uuid.UUID) -> AuditSession:
    """감사 세션이 열려 있는지 확인합니다. 없으면 LookupError, 종료됐으면 SessionClosed."""
    audit_session = session.get(AuditSession, audit_session_id, with_for_update={"read": True})
    if audit_session is None:
        raise LookupError(f"감사 세션이 없습니다: {audit_session_id}")
    if audit_session.status == AuditSessionStatus.CLOSED.value:
        raise SessionClosed(f"종료된 감사 세션입니다 ({audit_session.code}). 조회·ZIP Export·공개 승인 무효화만 할 수 있습니다")
    return audit_session
