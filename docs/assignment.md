# 담당자·책임자 자동 배정

| | |
|---|---|
| 담당 | 유수환 |
| 코드 | [`backend/app/action_items/assignment.py`](../backend/app/action_items/assignment.py) |
| 테스트 | [`tests/backend/action_items/test_assignment_with_db.py`](../tests/backend/action_items/test_assignment_with_db.py) |
| 계약 | [contracts §3.1](contracts.md) "담당자·책임자 배정", [proposal-people-registry.md](proposal-people-registry.md) |
| 상태 | 서비스 함수 구현. **API 엔드포인트(확인·배정 호출)는 아직 없음** — Action Item API PR에서 연결 |

## 흐름

```
CONFIRMED Action Item (evidence_type_codes)
   │ departments_for()  ── 부서가 2개 이상 → 422 (DRAFT에서 나누기)
   ▼
부서 1개 + 규칙 ID (master_data, QA fallback 포함)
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
- 기본 담당자는 **첫 번째 증빙 코드** 기준입니다. 같은 Action Item의 코드는 모두 같은 부서로 가므로(§3.1 부서 1개) 시연 데이터에서는 같은 사람입니다.
- 부서 매핑과 배정은 Python 표로 정합니다. LLM을 쓰지 않습니다 (contracts §0-4).
- 상태 전이는 상태 머신(신예림)을 거칩니다. CONFIRMED→ASSIGNED는 상태 머신이 이벤트를 남기지 않아 여기서 `DEPARTMENT_ASSIGNED`를 기록합니다.

## 다음 작업

| 할 일 | 담당 |
|---|---|
| "ASSIGNED부터 assignee_id·reviewer_id 필수" DB CHECK 제약 | 신예림 (이 함수가 값을 채우므로 이제 추가 가능) |
| Action Item API: 목록(`needs_reassignment` 포함)·수정·확정(`confirm_and_assign`)·수동 추가 | 유수환 |
| 담당자 변경 / 비활성 인원 재배정(`BACK_ROOM_LEAD`, `ASSIGNEE_CHANGED`) | 유수환 (+ 서버 권한 확인 신예림) |
