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
| SUBMITTED → QA_REVIEW | 해결되지 않은 **BLOCKING** Error Ticket이 없어야 함 | 없음 → 검증 모듈의 `VALIDATION_RUN` |
| SUBMITTED → COLLECTING | | 없음 → `VALIDATION_RUN` |
| QA_REVIEW → AUDIT_READY | BLOCKING 티켓 없음. **책임자 검토**: API(`decide_review`)는 그 건의 책임자(`reviewer_id`)만 결정 (P6, ADR-011) | `QA_REVIEW_DECIDED` (decision=APPROVED) |
| QA_REVIEW → COLLECTING | 사유 필수, 결정자는 위와 같음 | `QA_REVIEW_DECIDED` (decision=REJECTED) |
| AUDIT_READY → COLLECTING | | 없음 (**TBD**) |

- `AUDIT_READY`는 QA_REVIEW에서만 갈 수 있습니다 (테스트로 고정).
- WARNING 티켓(`POTENTIAL_GAP`)은 진행을 막지 않습니다.
- "없음"으로 표시한 전이는 contracts §6.1에 맞는 이벤트 이름이 없습니다. 특히 `AUDIT_READY → COLLECTING`(다시 열기)은 이 전이를 기록하는 이벤트가 아직 없어서, `ACTION_ITEM_STATUS_CHANGED` 같은 이벤트를 contracts에 추가할지 논의가 필요합니다.

## 2. Error Ticket

```
OPEN → ASSIGNED(담당 부서 필수) → FIX_IN_PROGRESS → RECHECK → RESOLVED
                                        ↑              │
                                        └ 재검증 실패 ───┘
(RESOLVED 전 어느 단계에서나) → REJECTED (사유 필수, 유효하지 않은 티켓 종결)
```

- `create_error_ticket()`이 `OPEN` 상태로 만들고 `ERROR_TICKET_CREATED`를 기록합니다.
- 모든 상태 변경은 `ERROR_TICKET_STATUS_CHANGED`(before·after·사유·담당 부서)로 기록합니다.
- `RESOLVED`·`REJECTED`는 종결 상태라 다시 움직일 수 없습니다.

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
- 다시 열기 등 이벤트 이름이 없는 전이의 기록 방식
