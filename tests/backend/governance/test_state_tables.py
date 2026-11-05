"""전이 표 자체를 검사하는 단위 테스트 (DB 없이 실행)."""

from app.db.enums import ActionItemStatus as AIS
from app.db.enums import ErrorTicketStatus as ETS
from app.governance.state_machine import (
    ACTION_ITEM_EVENTS,
    ACTION_ITEM_TRANSITIONS,
    ERROR_TICKET_TRANSITIONS,
)


def test_every_status_has_a_row():
    # 새 상태를 enum에만 추가하고 전이 표를 빠뜨리면 실패
    assert set(ACTION_ITEM_TRANSITIONS) == set(AIS)
    assert set(ERROR_TICKET_TRANSITIONS) == set(ETS)


def test_every_action_item_transition_has_an_event_decision():
    pairs = {(a, b) for a, targets in ACTION_ITEM_TRANSITIONS.items() for b in targets}
    assert pairs == set(ACTION_ITEM_EVENTS)


def test_every_action_item_status_is_reachable_from_draft():
    seen, stack = {AIS.DRAFT}, [AIS.DRAFT]
    while stack:
        for nxt in ACTION_ITEM_TRANSITIONS[stack.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    assert seen == set(AIS)


def test_closed_tickets_cannot_move():
    assert ERROR_TICKET_TRANSITIONS[ETS.RESOLVED] == frozenset()
    assert ERROR_TICKET_TRANSITIONS[ETS.REJECTED] == frozenset()


def test_no_shortcut_to_audit_ready():
    # AUDIT_READY로는 QA_REVIEW에서만 갈 수 있음
    sources = {a for a, targets in ACTION_ITEM_TRANSITIONS.items() if AIS.AUDIT_READY in targets}
    assert sources == {AIS.QA_REVIEW}
