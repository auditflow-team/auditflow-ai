"""Action Item 화면 번호 A-01 매기기 (contracts §3.1 "감사관 명단과 번호", 담당: 신예림 — DB 도우미).

번호를 붙이는 API(추출·직접 추가)는 유수환 담당입니다. 그 API가 Action Item을 만들 때 이 함수를 부르면 됩니다.
    item.display_no = next_display_no(session, request.auditor_id)

- 그 감사관 행을 잠그고(SELECT ... FOR UPDATE) 순번을 1 올립니다. 동시에 만들어도 번호가 겹치지 않습니다.
- 마지막 순번을 감사관 행에 저장하므로, Action Item이 지워지거나 나뉘어도 쓴 번호를 다시 쓰지 않습니다.
- 형식: {code}-{순번}. 2자리 0 채움(A-01), 100번째부터 3자리(A-100).
- (audit_session_id, display_no) UNIQUE 제약이 마지막 방어선입니다.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.db.models import Auditor


class UnknownAuditor(LookupError):
    pass


def format_display_no(code: str, seq: int) -> str:
    return f"{code}-{seq:02d}"


def next_display_no(session: Session, auditor_id: uuid.UUID) -> str:
    auditor = session.get(Auditor, auditor_id, with_for_update=True)
    if auditor is None:
        raise UnknownAuditor(f"감사관 {auditor_id}이(가) 없습니다")
    auditor.last_seq += 1
    session.flush()
    return format_display_no(auditor.code, auditor.last_seq)
