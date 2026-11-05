# 증빙 선택·제출·검증 사용법 (초안)

담당: 신예림 · 상태: **초안** · 코드: `backend/app/governance/evidence.py`

contracts [§5-B](contracts.md#b-검색-결과--rule-engine)와 [§6.1](contracts.md#61-반드시-기록할-이벤트--대상-confirmed--이벤트-이름-proposed)의 증빙·검증 이벤트를 구현합니다. 검색 결과는 증빙 **후보**일 뿐이고, 이 모듈로 선택해 제출한 문서만 검증합니다.

## 1. 함수

| 함수 | 하는 일 | 기록 이벤트 |
|---|---|---|
| `select_evidence(s, action_item_id, DocRef, actor=, attached_manually=False)` | 문서 버전 하나를 증빙으로 고릅니다. Action Item이 `ASSIGNED`면 `COLLECTING`으로 옮깁니다. 제외했던 문서는 같은 행을 되살립니다. | `EVIDENCE_SELECTED` (직접 첨부면 `EVIDENCE_ATTACHED`) |
| `exclude_evidence(s, action_item_id, document_id, actor=, reason=)` | 고른 증빙을 뺍니다. 사유가 필요하고, 행은 `EXCLUDED`로 남습니다. | `EVIDENCE_EXCLUDED` |
| `submit_evidence(s, action_item_id, actor=, page_source=None, expected_row_version=)` | 제출하고 Rule Engine으로 검증한 뒤, Error Ticket을 정리하고 다음 상태로 옮깁니다. | `EVIDENCE_SUBMITTED`, `VALIDATION_RUN`, `ERROR_TICKET_*` |

- 증빙은 `COLLECTING` 상태에서만 바꿀 수 있습니다. 다른 상태에서 바꾸려고 하면 `EvidenceError`가 납니다 (API에서는 409 `INVALID_STATE_TRANSITION`).
- commit은 호출자가 합니다. 중간에 실패하면 상태 변경, 티켓, 이벤트가 모두 함께 취소됩니다.
- **검증 범위는 저장된 값으로 만듭니다** (`scope_for`). 제품·Lot·변경은 Action Item 범위 칸에서, 기준일은 감사 세션의 `audit_date`에서 읽습니다. 검색도 같은 칸을 읽어서, 검색과 검증의 범위가 같습니다 (contracts §3.1).
  - 범위 칸이 NULL이면(확정 때 '제한 없음'으로 명시) 그 항목은 검사하지 않고, `VALIDATION_RUN`의 `unrestricted_scope_fields`에 남깁니다.
- **필수 증빙도 저장된 값으로 만듭니다.** Action Item의 `evidence_type_codes` → `master_data.required_codes_for`(Required Evidence Matrix, 유수환). 호출자는 필수 기준을 넘길 수 없습니다. `VALIDATION_RUN.required_evidence`에 `matrix_version`·`requested_codes`·`required_codes`가 남습니다 (`required_codes`가 `null`이면 판단 불가 → `POTENTIAL_GAP`).
- 사용자가 고른 DocRef(버전·해시)는 그대로 저장합니다. 등록된 값과 맞는지는 Rule Engine이 검사합니다 (예: 해시가 다르면 `WRONG_VERSION`).

## 2. 제출할 때 일어나는 일

1. `COLLECTING → SUBMITTED`로 옮깁니다. 선택된 증빙은 `SUBMITTED`가 됩니다.
2. Rule Engine으로 검증하고 `VALIDATION_RUN`을 기록합니다. 기록에는 규칙 버전, 통과 여부, finding 목록이 들어갑니다.
   - `page_source`를 주면 Context Checker가 본문도 검사합니다. 검사 상태와 파서 버전은 `context_check`에 남습니다 ([context-checker.md](context-checker.md)).
3. Error Ticket을 정리합니다.

| 경우 | 처리 |
|---|---|
| 새로 나온 오류 | 티켓을 만듭니다. WARNING(`POTENTIAL_GAP`)도 만들지만, WARNING 티켓은 진행을 막지 않습니다. |
| 같은 오류(오류 코드·규칙·문서가 같음)의 열린 티켓이 이미 있음 | 새로 만들지 않습니다. |
| `RECHECK` 티켓의 오류가 사라짐 | `RESOLVED`로 바꿉니다. |
| `RECHECK` 티켓의 오류가 그대로 나옴 | `FIX_IN_PROGRESS`로 되돌립니다. |
| 그 밖의 열린 티켓 | 그대로 둡니다. 담당자가 고친 뒤 `RECHECK`로 옮겨야 합니다. |

4. 열린 BLOCKING 티켓이 하나도 없으면 `QA_REVIEW`로, 있으면 `COLLECTING`(보완)으로 옮깁니다.
   - 이번 검증에서 오류가 사라졌어도, 그 티켓이 아직 `RECHECK`가 아니면 QA로 넘어가지 않습니다. 사람이 수정을 확인하는 단계를 건너뛰지 않기 위해서입니다.

## 3. 아직 정하지 않은 것 (TBD / 미구현)

| 항목 | 현재 |
|---|---|
| 선택할 때의 ACL 검사 (contracts §5-B 권한) | 하지 않습니다. 역할 값이 TBD이기 때문입니다. 외부 공개는 Release Gate가 따로 막습니다. |
| 티켓 담당 부서 자동 지정 | 하지 않습니다. 담당자가 `ASSIGNED`로 옮길 때 부서를 지정합니다. |
| HTTP API | 아직 없습니다. FastAPI 앱이 생기면 `/api/v1/action-items/{id}/evidence...`로 연결합니다. |
