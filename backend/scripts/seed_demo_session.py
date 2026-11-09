"""시연용 감사 세션 1건을 DB에 넣습니다. (담당: 유수환)

사용법 (backend/ 폴더에서, 마이그레이션 후):
    DATABASE_URL=... python -m scripts.seed_demo_session

- 화면(frontend/src/mocks/index.ts MOCK_SESSION)이 쓰는 세션 ID와 같게 만듭니다. 실제 API 모드에서 이 세션에
  감사 요청·Action Item이 쌓입니다. 감사 세션 시작 방식은 아직 TBD(contracts §9)라 시연용으로만 씁니다.
- 기준일(audit_date)은 Rule Engine 평가 기준일과 같은 2026-11-05입니다 (scripts/evaluate_rules.py).
- id 기준 덮어쓰기라 여러 번 돌려도 결과가 같습니다. 이미 있으면 이름·기준일만 맞추고, 상태(종료 여부)는 바꾸지 않습니다.
- 감사관 A·B 2명도 넣습니다 (contracts §3.1 "감사관 명단과 번호", MVP는 시드로만 등록). auditor_id를 고정해
  화면 MOCK(frontend/src/mocks/index.ts MOCK_AUDITORS)과 같게 둡니다. 이미 쓴 번호(last_seq)는 건드리지 않습니다.
- 감사관 고정 일정(FIXED: 투어·인터뷰)과 점심(BREAK)도 넣습니다 (contracts §3.4 "FIXED·BREAK는 MVP에서 시드로"). 고정 ID라
  없을 때만 넣고, 이미 있으면(취소했어도) 그대로 둡니다. 시각은 기준일 한국 시각입니다.
"""

from __future__ import annotations

import sys
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.db.models import AuditSession, Auditor, ScheduleSlot
from app.db.session import get_engine

# frontend/src/mocks/index.ts MOCK_SESSION.audit_session_id 와 같아야 합니다
DEMO_SESSION_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
DEMO_SESSION_CODE = "AUD-DEMO-01"
DEMO_SESSION_TITLE = "FDA Mock Audit"
DEMO_AUDIT_DATE = date(2026, 11, 5)
# (auditor_id, code, name) — frontend/src/mocks/index.ts MOCK_AUDITORS 와 같아야 합니다
DEMO_AUDITORS = (
    (uuid.UUID("00000000-0000-4000-8000-0000000000c1"), "A", "감사관 A"),
    (uuid.UUID("00000000-0000-4000-8000-0000000000c2"), "B", "감사관 B"),
)

KST = timezone(timedelta(hours=9))
# (slot_id, 감사관 code, kind, label, 시작 HH:MM, 분) — 화면 MOCK_SCHEDULE(frontend/src/mocks/index.ts)의 고정 일정·휴식과 같은 시간
DEMO_FIXED_SLOTS = (
    (uuid.UUID("00000000-0000-4000-8000-0000000000d1"), "A", "FIXED", "교육훈련 기록 리뷰", "10:30", 30),
    (uuid.UUID("00000000-0000-4000-8000-0000000000d2"), "B", "FIXED", "생산 현장 투어", "10:30", 60),
    (uuid.UUID("00000000-0000-4000-8000-0000000000d3"), "A", "BREAK", "점심", "12:00", 60),
    (uuid.UUID("00000000-0000-4000-8000-0000000000d4"), "B", "BREAK", "점심", "12:00", 60),
    (uuid.UUID("00000000-0000-4000-8000-0000000000d5"), "B", "FIXED", "생산 책임자 인터뷰", "13:00", 30),
)


def _seed_fixed_slots(session: Session) -> bool:
    """고정 일정·휴식을 없을 때만 넣습니다. 넣은 것이 있으면 True."""
    by_code = {code: auditor_id for auditor_id, code, _ in DEMO_AUDITORS}
    added = False
    for slot_id, code, kind, label, hhmm, minutes in DEMO_FIXED_SLOTS:
        if session.get(ScheduleSlot, slot_id) is not None:
            continue
        h, m = map(int, hhmm.split(":"))
        starts = datetime(DEMO_AUDIT_DATE.year, DEMO_AUDIT_DATE.month, DEMO_AUDIT_DATE.day, h, m, tzinfo=KST)
        session.add(ScheduleSlot(id=slot_id, audit_session_id=DEMO_SESSION_ID, auditor_id=by_code[code], kind=kind, label=label,
                                 starts_at=starts, ends_at=starts + timedelta(minutes=minutes)))  # fmt: skip
        added = True
    session.flush()
    return added


def _seed_auditors(session: Session) -> bool:
    """감사관 A·B를 넣거나 이름을 맞춥니다. 바뀐 것이 있으면 True."""
    changed = False
    for auditor_id, code, name in DEMO_AUDITORS:
        row = session.get(Auditor, auditor_id)
        if row is None:
            session.add(Auditor(auditor_id=auditor_id, audit_session_id=DEMO_SESSION_ID, code=code, name=name))
            changed = True
        elif (row.code, row.name) != (code, name):
            row.code, row.name = code, name
            changed = True
    session.flush()
    return changed


def seed_demo_session(session: Session) -> str:
    """'created' 또는 'updated' 또는 'unchanged'. commit은 호출자가 합니다."""
    row = session.get(AuditSession, DEMO_SESSION_ID)
    if row is None:
        session.add(AuditSession(id=DEMO_SESSION_ID, code=DEMO_SESSION_CODE, title=DEMO_SESSION_TITLE, audit_date=DEMO_AUDIT_DATE))
        session.flush()
        _seed_auditors(session)
        _seed_fixed_slots(session)
        return "created"
    want = {"code": DEMO_SESSION_CODE, "title": DEMO_SESSION_TITLE, "audit_date": DEMO_AUDIT_DATE}
    session_same = all(getattr(row, k) == v for k, v in want.items())
    for k, v in want.items():
        setattr(row, k, v)
    session.flush()
    auditors_changed = _seed_auditors(session)
    slots_added = _seed_fixed_slots(session)
    return "unchanged" if session_same and not auditors_changed and not slots_added else "updated"


def main() -> int:
    with Session(get_engine()) as session, session.begin():
        result = seed_demo_session(session)
    codes = "·".join(code for _, code, _ in DEMO_AUDITORS)
    print(f"[seed 완료] 시연 감사 세션 {DEMO_SESSION_ID} ({DEMO_SESSION_CODE}, 기준일 {DEMO_AUDIT_DATE}, 감사관 {codes}, "
          f"고정 일정·휴식 {len(DEMO_FIXED_SLOTS)}칸) — {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
