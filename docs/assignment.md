# 담당자·책임자 자동 배정

| | |
|---|---|
| 담당 | 유수환 |
| 코드 | [`backend/app/action_items/assignment.py`](../backend/app/action_items/assignment.py) |
| 테스트 | [`tests/backend/action_items/test_assignment_with_db.py`](../tests/backend/action_items/test_assignment_with_db.py) |
| 계약 | [contracts §3.1](contracts.md) "담당자·책임자 배정", [proposal-people-registry.md](proposal-people-registry.md) |
| 상태 | 구현. API: `POST /api/v1/action-items/{id}/confirm`가 `confirm_and_assign`을 부름, 목록·단건 조회에 `needs_reassignment` ([api.md §4](api.md#4-등록된-라우터)). 담당자 변경 `POST /api/v1/action-items/{id}/reassign` (2026-11-09, 경로 PROPOSED) |

## 흐름

```
CONFIRMED Action Item (evidence_type_codes)
   │ departments_for()  ── 부서가 여러 개여도 진행 (2026-11-13 ADR-017), 모두 부서 배정 행·payload `departments`에 기록
   ▼
첫 번째 증빙 코드의 부서 + 규칙 ID (master_data, QA fallback 포함)
   │ default_assignees[첫 번째 증빙 코드]  (코드가 없으면 OTHER)
   ▼
기본 담당자 ── 비활성·ASSIGNEE 없음·부서 불일치 → 409 DEFAULT_ASSIGNEE_UNAVAILABLE
   │ people.reviewer_id
   ▼
등록 책임자 ── 없음·비활성·REVIEWER 없음 → 409 DEFAULT_ASSIGNEE_UNAVAILABLE
   ▼
department_assignments 1행 + action_items.assignee_id·reviewer_id 저장 → 상태 머신으로 ASSIGNED
+ DEPARTMENT_ASSIGNED 기록 (부서, 규칙 ID, 기준 증빙 코드, 담당자, 책임자, 규칙 버전)
```

| 함수 | 하는 일 |
|---|---|
| `resolve_assignment(session, codes)` | 배정 결과를 계산만 함 (DB에 쓰지 않음) |
| `assign_action_item(session, id, actor=…)` | CONFIRMED → 배정 → ASSIGNED |
| `confirm_and_assign(session, id, actor=…, unrestricted_scope_fields=…)` | 확인 화면의 '확정': DRAFT → CONFIRMED → 배정 → ASSIGNED (한 트랜잭션) |
| `needs_reassignment_map(session, items)` | 담당자나 책임자가 비활성이면 True. **조회할 때 계산**하고 저장하지 않음. 상태값이 아님 |

## 규칙

- **값을 그대로 저장합니다.** 배정 뒤에 등록표(기본 담당자·책임자)가 바뀌어도 이미 배정된 Action Item은 바뀌지 않습니다.
- **자동으로 다른 사람을 고르지 않습니다.** 기본 담당자나 책임자를 쓸 수 없으면 오류로 멈춥니다. 오류가 나면 아무것도 쓰지 않습니다(트랜잭션 롤백).
- 기본 담당자는 **첫 번째 증빙 코드** 기준입니다. 부서가 섞인 Action Item(2026-11-13부터 허용, contracts §3.1)도 첫 번째 코드의 부서·담당자에게 배정합니다.
- 부서 매핑과 배정은 Python 표로 정합니다. LLM을 쓰지 않습니다 (contracts §0-4).
- 상태 전이는 상태 머신(신예림)을 거칩니다. CONFIRMED→ASSIGNED는 상태 머신이 이벤트를 남기지 않아 여기서 `DEPARTMENT_ASSIGNED`를 기록합니다.

## 담당자 변경 · 비활성 인원 재배정

contracts §3.1 P5, [proposal-people-registry.md §4](proposal-people-registry.md) (2026-11-06 합의) 그대로입니다. 코드: `reassign_action_item()`, 테스트: [`tests/backend/api/test_reassign_api.py`](../tests/backend/api/test_reassign_api.py).

```
요청: POST /api/v1/action-items/{id}/reassign  {new_assignee_id, reason, expected_row_version?}
   │ 역할이 ASSIGNEE·BACK_ROOM_LEAD가 아니면 → 403 ROLE_NOT_ALLOWED (대상 조회 전에)
   ▼
ASSIGNEE ── 그 건의 담당자 본인이 아니면 403 NOT_ITEM_ASSIGNEE
   │         새 담당자: 같은 부서 · 활성 · ASSIGNEE 역할 · 지금 담당자와 다름
BACK_ROOM_LEAD ── 담당자·책임자가 모두 활성이면 409 REASSIGNMENT_NOT_NEEDED
   │               담당자 비활성 → 새 담당자를 고름 / 책임자만 비활성 → 담당자 그대로(new_assignee_id 없음)
   ▼
ASSIGNED·COLLECTING만 (아니면 409 STATUS_NOT_REASSIGNABLE) · row_version 확인
   ▼
책임자 = 새(또는 그대로인) 담당자의 등록 책임자 (쓸 수 없으면 422 REVIEWER_UNAVAILABLE, 자동으로 다른 사람을 고르지 않음)
   ▼
assignee_id·reviewer_id 저장 + ASSIGNEE_CHANGED(before·after·reason·trigger) — 상태·status_changed_at은 그대로
```

- **경과 시간은 재배정해도 다시 시작하지 않습니다.** 감사 대응의 기준은 감사관이 요청한 뒤 지난 시간이라 `status_changed_at`을 그대로 둡니다 (2026-11-09 유수환 결정).
- 다른 부서 사람으로 바꾸는 경우는 TBD (contracts §9) → MVP는 같은 부서만 (422 `DEPARTMENT_MISMATCH`).
- 화면에서 고를 사람 목록은 인원 조회 API(`GET /api/v1/people`, 읽기 전용)로 가져옵니다. 실제로 바꿀 수 있는지는 이 API가 다시 확인합니다.

## Back Room 카드 표시 (2026-11-09 유수환 결정)

화면 규칙은 [`frontend/src/features/action-items/cardLogic.ts`](../frontend/src/features/action-items/cardLogic.ts) 한 곳에 있고 테스트로 확인합니다.

| 항목 | 규칙 |
|---|---|
| 담당 · 책임 | 인원 조회 API로 ID를 이름으로 바꿔 표시 (모르는 ID는 그대로) |
| 경과 시간 | `status_changed_at`부터 지난 시간. **1시간(60분)을 넘으면 주황색.** 사람이 움직여야 하는 `ASSIGNED`·`COLLECTING`·`QA_REVIEW`만 (자동 검증 중 `SUBMITTED`, 감사 대기 `AUDIT_READY`는 제외). 재배정해도 다시 시작하지 않음 |
| 내 담당 | 시연용 역할 전환의 현재 사람 기준. 담당자 = 그 건의 담당자 / 책임자 = 그 건의 책임자이고 검토 대기 / Back Room Lead = 재배정 필요한 건("재배정 필요") / 그 외 없음 |
| 순서 | 내 담당 → 그 밖 → 배정 전. 같은 묶음 안에서는 원래 순서 (2026-11-11부터 Back Room 기본 정렬은 Response 지연 순, 이 순서는 "내 담당 먼저" 선택지 — 아래 화면 구성) |
| 배정 전 (`DRAFT`·`CONFIRMED`) | 흐리게 + "Front Room 확인 대기" |
| 담당자 변경 버튼 | 담당자 본인(`ASSIGNED`·`COLLECTING`) → "담당자 변경", Back Room Lead(재배정 필요) → "재배정". 그 밖의 역할에는 보이지 않음. 서버가 다시 확인 |
| 변경 창 | 같은 부서 · 활성 · ASSIGNEE 역할 · 지금 담당자가 아닌 사람만. 사유 필수. 책임자만 비활성이면 담당자 선택 없이 "책임자 다시 지정" |
| 🔔 알림 8번 | `ASSIGNEE_CHANGED` → 새 담당자("담당으로 바뀌었습니다")와 Back Room Lead("담당자가 A → B로 바뀌었습니다"). 바꾼 본인은 받지 않음. 서버 Audit Trail 기록을 읽어 보여 주므로 새로고침해도 다시 볼 수 있음 (읽음 표시만 브라우저에 저장) |

## Back Room 화면 구성 (2026-11-11 유수환 결정, 초안)

규칙은 [`frontend/src/features/back-room/logic.ts`](../frontend/src/features/back-room/logic.ts) 한 곳에 있고 테스트로 확인합니다. 위 카드 표시 규칙(경과 시간 기준·내 담당·담당자 변경 버튼)은 그대로 씁니다.

| 항목 | 규칙 |
|---|---|
| 통합 목록 | 탭 **Action Item / Error**. 행을 누르면 목록이 왼쪽으로 접히고(Action item · Status만) 오른쪽에 작업 창. 닫기를 누르면 다시 펼침 |
| Action Item 열 | Action item(번호·제목) · 담당자 · 책임자(재배정 필요 표시) · Status · Response. 감사 대기 건은 Front Room 결과(대응 중·Pass·Fail)가 있으면 Status 자리에 결과를 표시 (상태는 그대로, contracts §5-H) |
| 필터 | 감사관(번호 앞글자, 새 열 없음) · 담당자 · Status(7개 + **Front Room Fail**) |
| 정렬 | 기본 **Response 지연 순**: 사람이 움직일 상태(배정 완료·수집 중·검토 대기)를 오래된 순 → 검증 중·감사 대기 → 배정 전. "내 담당 먼저"(위 카드 순서)로 바꿀 수 있음 |
| Response | 지금 상태가 된 뒤 흐른 시간. 1시간 넘으면 빨간불 — 위 경과 시간과 같은 기준, **표시만** |
| Error 탭 | 열린 Error Ticket을 오래된 순으로. 종류 🤖 규칙 검증 / 👤 책임자 반려 / 👤 문제 보고(`created_stage`). 사유 = 규칙 오류 이름, 사람이 만든 티켓은 ETC(커서를 올리면 `ticket_reason`). 필터: 종류 · 만든 사람 · 사유 |
| 작업 창 | 상태별 제목: 배정 완료·수집 중 → 관련 문서 Top 5(검색 패널 + 증빙 패널), 검토 대기 → 제출 문서 확인, 감사 대기 → 공개 승인, Error 행 → 보완. 패널은 각 담당자 컴포넌트를 그대로 씀. "진행할 사람"(담당자·책임자·QA)과 지금 역할로 진행 가능한지를 안내 (서버가 다시 확인) |
| 대응 상황 | Back room / 복도 / Front room은 모든 화면 하단 Room 현황 줄 |

## 다음 작업

| 할 일 | 담당 |
|---|---|
| "ASSIGNED부터 assignee_id·reviewer_id 필수" DB CHECK 제약 | 신예림 (이 함수가 값을 채우므로 이제 추가 가능) |
| 검토 대기(`QA_REVIEW`) 중 책임자가 비활성이 된 경우의 재지정 | TBD — 지금은 `ASSIGNED`·`COLLECTING`에서만 바꿀 수 있음 |
