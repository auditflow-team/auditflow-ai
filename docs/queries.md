# 화면용 조회 함수 (초안)

담당: 신예림 · 상태: **초안** · 코드: `backend/app/governance/queries.py`

Error List, 증빙 패널, QA Review 화면에 필요한 데이터를 돌려주는 **읽기 전용** 함수입니다. 상태를 바꾸지 않고 Audit Trail에도 기록하지 않습니다. API 계층이 생기면 이 결과를 `to_json_value`로 바꿔 그대로 응답합니다.

| 함수 | 화면 | 돌려주는 것 |
|---|---|---|
| `list_error_tickets(s, audit_session_id=, action_item_id=, statuses=, severities=, assigned_department=, open_only=, limit=50, offset=0)` | Error List | `Page[TicketView]`: contracts §2 목록 형식 `{items, total, limit, offset}`. BLOCKING이 먼저, 같은 심각도 안에서는 오래된 것부터. 사람이 만든 `OTHER` 티켓은 `created_stage`·`created_by`·`ticket_reason`이 채워지고, 나머지 티켓은 null (contracts §4.3) |
| `evidence_status(s, action_item_id)` | 증빙 패널 | 선택한 증빙(제외 사유·문서 제목 `title` 포함), 열린 티켓, 최근 `VALIDATION_RUN` 요약 |
| `qa_review_queue(s, audit_session_id, limit=, offset=)` | QA Review | `QA_REVIEW` 상태 Action Item, 제출된 DocRef, QA가 확인할 WARNING 티켓, **문서별** 공개 승인 상태(`ACTIVE`·`REVOKED`·`NONE`) |

- 상태를 바꾸는 요청에 다시 보내야 하는 `row_version`도 함께 돌려줍니다 (동시 수정 감지용).
- 공개 승인 상태는 Action Item 상태(`AUDIT_READY`)와 **따로** 보여 줍니다. 대응 준비 완료와 공개 승인은 다른 개념입니다 (contracts §4.4).
- 같은 DocRef에 무효화된 승인과 새 승인이 함께 있으면, 행 순서와 상관없이 `ACTIVE`로 봅니다 (`release_status_of`).
- 잘못된 필터 값이나 `limit`(1~500 밖)은 `QueryError`로 거부합니다 (API에서는 422).

## 아직 없는 것 (TBD)
- **ACL:** 누가 어떤 티켓·문서를 볼 수 있는지는 역할 값이 TBD라 아직 적용하지 않았습니다. API 단계에서 추가합니다.
- **HTTP API:** FastAPI 앱(공용 진입점)을 누가 만들지 팀에서 정해야 합니다.
