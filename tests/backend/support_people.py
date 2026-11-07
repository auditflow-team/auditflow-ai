"""테스트용 담당자·책임자 (담당: 신예림).

contracts §3.1: ASSIGNED부터 담당자·책임자가 필수입니다 (DB CHECK ck_action_items_assignee_required_after_confirm).
테스트에서 Action Item을 ASSIGNED 이후 상태로 직접 만들 때 이 값을 함께 넣으세요.
    ActionItem(..., status="COLLECTING", **test_assignment(session))
테스트 전용 2명(t-reviewer, t-assignee)을 없을 때만 만듭니다. 시연 인원(seed_people)과 겹치지 않습니다.
"""

from app.db.models import Person

TEST_REVIEWER = "t-reviewer"
TEST_ASSIGNEE = "t-assignee"


def test_assignment(session) -> dict:
    if session.get(Person, TEST_REVIEWER) is None:
        session.add(Person(person_id=TEST_REVIEWER, name="테스트 책임자", department_code="QA", roles=["REVIEWER"]))
        session.flush()
    if session.get(Person, TEST_ASSIGNEE) is None:
        session.add(Person(person_id=TEST_ASSIGNEE, name="테스트 담당자", department_code="VALIDATION",
                           roles=["ASSIGNEE"], reviewer_id=TEST_REVIEWER))  # fmt: skip
        session.flush()
    return {"assignee_id": TEST_ASSIGNEE, "reviewer_id": TEST_REVIEWER}


test_assignment.__test__ = False  # pytest가 테스트 함수로 수집하지 않게
