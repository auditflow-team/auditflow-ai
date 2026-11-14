# 업무 상태 머신 (초안)

담당: 신예림 · 상태: **초안 (전이 규칙 PROPOSED)** · 코드: `backend/app/governance/state_machine.py`

상태 **값**은 contracts §4.1(Action Item, PROPOSED)·§4.3(Error Ticket, CONFIRMED)을 따릅니다. 어떤 상태에서 어떤 상태로 갈 수 있는지(**전이 규칙**)는 상태 머신 담당자 자율입니다(contracts §4.1).

**다른 모듈은 상태 값을 직접 쓰지 않고 아래 함수를 거칩니다.**

## 1. Action Item

```
DRAFT ─확인→ CONFIRMED ─부서 매핑→ ASSIGNED ─수집 시작→ COLLECTING ─제출→ SUBMITTED
                                                        ↑                     │
                                                        ├──── 검증 실패 ────────┤
                                                        │                     ↓ 검증 통과
                                                        ├── QA 반려(사유 필수) ── QA_REVIEW
                                                        │                     ↓ QA 승인
                                                        └──── 다시 열기 ─────── AUDIT_READY
```

**모든 전이**는 `ACTION_ITEM_STATUS_CHANGED`(before·after·사유) 1건을 남기고 `status_changed_at`을 같은 트랜잭션 시각으로 바꿉니다 (contracts §3.1·§6.1, #90 합의). 아래 표의 업무 이벤트는 그와 별도로 함께 남습니다.

| 전이 | 조건 | Audit 이벤트 (contracts §6.1) |
|---|---|---|
| DRAFT → CONFIRMED | 빈 범위 칸(제품·Lot·변경)은 `unrestricted_scope_fields`로 '제한 없음'을 명시해야 함. 값이 있는 칸은 '제한 없음'으로 보낼 수 없음 (contracts §3.1) | `ACTION_ITEM_CONFIRMED` (payload에 `scope`, `unrestricted_scope_fields`) |
| CONFIRMED → ASSIGNED | 담당자·책임자(`assignee_id`·`reviewer_id`)가 있고 서로 달라야 함 (contracts §3.1, DB CHECK와 같은 규칙) | 없음 → 부서 매핑 모듈의 `DEPARTMENT_ASSIGNED`로 남김 |
| ASSIGNED → COLLECTING | | 없음 → 증빙 선택 시 `EVIDENCE_SELECTED` |
| COLLECTING → SUBMITTED | | `EVIDENCE_SUBMITTED` |
| SUBMITTED → QA_REVIEW | 해결되지 않은 **BLOCKING** Error Ticket이 없어야 함. 단, 책임자가 만든 OTHER 티켓 중 `RECHECK`인 것은 막지 않음 (아래 §2) | 없음 → 검증 모듈의 `VALIDATION_RUN` |
| SUBMITTED → COLLECTING | | 없음 → `VALIDATION_RUN` |
| QA_REVIEW → AUDIT_READY | BLOCKING 티켓 없음. **책임자 검토**: API(`decide_review`)는 그 건의 책임자(`reviewer_id`)만 결정 (P6, ADR-011) | `QA_REVIEW_DECIDED` (decision=APPROVED) |
| QA_REVIEW → COLLECTING | 사유 필수(공백만은 안 됨), 결정자는 위와 같음. 같은 트랜잭션에서 OTHER 티켓 1건 생성 (아래 §2) | `QA_REVIEW_DECIDED` (decision=REJECTED) + `ERROR_TICKET_CREATED` |
| AUDIT_READY → COLLECTING | 그 건에 **확정(CONFIRMED) 일정 칸이 있으면 거부** — 일정을 먼저 취소 (contracts §3.4, #90). 상태 머신은 일정 테이블을 읽기만 함 | `ACTION_ITEM_STATUS_CHANGED`만 |

- `AUDIT_READY`는 QA_REVIEW에서만 갈 수 있습니다 (테스트로 고정).
- WARNING 티켓(`POTENTIAL_GAP`)은 진행을 막지 않습니다.
- "없음"으로 표시한 전이는 contracts §6.1에 맞는 이벤트 이름이 없습니다. 이 전이들도 `ACTION_ITEM_STATUS_CHANGED`(#90)로 모두 기록됩니다.

## 2. Error Ticket

```
OPEN → ASSIGNED(담당 부서 필수) → FIX_IN_PROGRESS → RECHECK → RESOLVED
                                        ↑              │
                                        └ 재검증 실패 ───┘
(RESOLVED 전 어느 단계에서나) → REJECTED (사유 필수, 유효하지 않은 티켓 종결)
```

> 2026-11-13 자동 진행 ([contracts §4](contracts.md)): 다시 제출하면 규칙 티켓을 서버가 `RECHECK`까지 옮겨 재검증하고(`evidence._advance_to_recheck`), 사람이 만든 `OTHER` 티켓은 만들 때 부서 자동 배정 후 `FIX_IN_PROGRESS`로 시작합니다(`create_other_ticket`). 담당자는 OTHER 티켓에 '수정 완료'(`RECHECK`)만 누릅니다.

- `create_error_ticket()`이 `OPEN` 상태로 만들고 `ERROR_TICKET_CREATED`를 기록합니다.
- 모든 상태 변경은 `ERROR_TICKET_STATUS_CHANGED`(before·after·사유·담당 부서)로 기록합니다.
- `RESOLVED`·`REJECTED`는 종결 상태라 다시 움직일 수 없습니다.

### 2-1. 사람이 만드는 OTHER 티켓 (contracts §4.3, #90)

| 단계 | 만드는 곳 | 닫는 곳 |
|---|---|---|
| `REVIEWER` (책임자 검토) | `decide_review` 반려 — 상태 전이와 **같은 트랜잭션**에서 반려 사유로 1건 | 담당자가 고쳐 `RECHECK`로 옮기면 다시 제출해도 QA_REVIEW 진입을 막지 않음. 책임자가 **승인하면 `RESOLVED`**, **다시 반려하면 `FIX_IN_PROGRESS`**(+ 이번 사유로 새 OTHER 1건) |
| `ASSIGNEE` (담당자) | `report_assignee_problem` — Back Room Error 탭 '문제 보고' → `POST /api/v1/action-items/{id}/error-tickets` (2026-11-09 유수환 제안). 그 건의 담당자만(403 `NOT_ITEM_ASSIGNEE`), `ASSIGNED`·`COLLECTING`에서만(409), 사유 필수(공백만이면 422), 문서를 지정하면 검색 허용 범위 안의 등록 문서만(범위 밖·없는 문서 모두 403 `OUTSIDE_ACL_SCOPE`) | `RECHECK`인 것은 담당자 제출(`submit_evidence`)로 `RESOLVED` |
| `QA` (QA 검토, 2026-11-13 ADR-018) | `qa_check.decide_qa` Fail — `AUDIT_READY → COLLECTING`, 공개 승인 무효화와 **같은 트랜잭션**에서 사유로 1건 (같은 문서를 제출한 다른 건이 QA 승인 상태면 그 문서 승인은 남김, 2026-11-14). 건별 QA 승인 기록(`qa_approved_by`·`at`)은 `AUDIT_READY`를 떠나는 모든 전이에서 상태 머신이 비우고 `ACTION_ITEM_STATUS_CHANGED.payload.qa_approval_cleared=true`를 남김 | 담당자가 고쳐 `RECHECK` → 다시 제출(QA_REVIEW 진입을 막지 않음) → 책임자 승인(AUDIT_READY 진입을 막지 않음) → QA가 **승인하면 `RESOLVED`**, **다시 Fail이면 `FIX_IN_PROGRESS`**(+ 새 QA 티켓) |

- OTHER는 항상 `BLOCKING`이고 **재검증으로 자동 해결되지 않습니다**. `RECHECK` 전(OPEN·ASSIGNED·FIX_IN_PROGRESS)이면 제출·승인을 막습니다.
- 책임자 승인 때는 `RECHECK`인 책임자 단계 OTHER를 먼저 닫고 나서 BLOCKING 검사를 하므로, 아직 고치지 않은 OTHER가 남아 있으면 승인이 거부됩니다.
- `create_error_ticket()`(Rule Engine 경로)은 `OTHER`를 받지 않습니다(`ValueError`).
- 기록: `ERROR_TICKET_CREATED`·`ERROR_TICKET_STATUS_CHANGED` payload 모두 `created_stage`·`created_by`·`ticket_reason`. **티켓을 만든 사유는 `ticket_reason`, 상태 변경 사유는 `reason`** (2026-11-09 최윤지 합의).

## 2-2. 감사 종료 뒤 변경 금지 (contracts §3.5)

- QA Head 종료: `app.governance.audit_session.close_audit_session` (`POST /api/v1/audit-sessions/{id}/close`). QA_HEAD만(403) → 세션 존재(404) → 이미 종료(409) → 미완료 확인.
  - 미완료 = `AUDIT_READY`가 아닌 Action Item 또는 열린 Error Ticket. 있으면 `acknowledge_incomplete=true`와 사유(공백 불가)가 있어야 종료되고, 없으면 409 + `details.incomplete`(`action_item_id`·`display_no`·`status`)·`open_error_ticket_ids`.
  - `AUDIT_SESSION_CLOSED` payload: `incomplete`, `open_error_ticket_ids`, `reason`, `acknowledge_incomplete`. 세션에 `closed_by`·`closed_at`.
- 종료 뒤 막는 곳(409 `INVALID_STATE_TRANSITION`, `details.reason`=`AUDIT_SESSION_CLOSED`): Action Item 상태 전이(책임자 결정 포함), Error Ticket 생성·상태 변경(담당자 문제 보고 포함), 증빙 선택·제외·제출, 공개 승인. **공개 승인 무효화·조회·Audit Trail 조회는 그대로.**
- 확인 함수 `app.governance.session_guard.ensure_session_open`은 세션 행을 `FOR SHARE`로 읽고, 종료는 `FOR UPDATE`로 잠급니다. 종료와 동시에 온 변경은 종료가 끝날 때까지 기다린 뒤 거부됩니다(테스트로 확인). 유수환 API(Action Item 수정·배정·일정·Front Room 결과)도 이 함수를 씁니다.

## 3. 동시 수정과 오류

| 상황 | 예외 | API 응답 (예정) |
|---|---|---|
| 허용되지 않은 전이, 조건 미충족 | `InvalidTransition` | 409 `INVALID_STATE_TRANSITION` (contracts §2) |
| 대상 없음 | `NotFound` | 404 |
| 호출자가 본 `row_version`과 현재 값이 다름 | `StaleVersion` (DB 수준 충돌 `StaleDataError`도 같음) | 409 `ROW_VERSION_CONFLICT` (contracts §2, 2026-11-06 합의) |

- 상태 변경과 Audit 기록은 같은 트랜잭션에 들어가고, commit은 호출자가 합니다.
- 대상 행은 `SELECT ... FOR UPDATE`로 잠근 뒤 바꿉니다.

## 4. 아직 정하지 않은 것

- 역할별 권한(누가 어떤 전이를 할 수 있는지): 역할 값 목록이 TBD라 아직 검사하지 않습니다. ACL 작업에서 추가합니다.
- `StaleVersion`의 API 오류 코드
