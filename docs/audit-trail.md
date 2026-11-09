# Audit Trail 사용법 (초안)

담당: 신예림 · 상태: **초안** · 코드: `backend/app/governance/audit_trail.py`

contracts [§5-D](contracts.md#d-모든-모듈--audit-trail), [§6](contracts.md#6-audit-trail-연동-조건)의 구현입니다. **모든 담당자는 이 모듈로만 기록하고, `audit_events` 테이블에 직접 쓰지 않습니다.**

## 1. 기록하기

```python
from app.governance.audit_trail import ActorContext, EventType, record_event

with Session(engine) as s, s.begin():          # 업무 변경과 같은 트랜잭션
    item.status = "CONFIRMED"
    record_event(
        s,
        event_type=EventType.ACTION_ITEM_CONFIRMED,
        actor=ActorContext("demo-user", "FRONT_ROOM", None),
        entity_type="action_item",
        entity_id=item.id,
        audit_session_id=item.audit_session_id,
        payload={"before": "DRAFT", "after": "CONFIRMED"},
    )
```

- `record_event`는 **commit하지 않습니다.** 호출자의 트랜잭션에 기록을 추가만 합니다.
  - 업무 변경과 기록이 함께 저장되거나 함께 취소됩니다.
  - 기록이 실패하면 업무 변경도 완료되지 않습니다 (contracts §5-D, PROPOSED).
- `event_type`은 contracts §6.1에 있는 37개 이름만 받습니다 (2026-11-06 #47 합의로 ASSIGNEE_CHANGED·DOCUMENT_PRESENTED·FRONT_ROOM_RESULT_RECORDED, #64 합의로 PERSON_REGISTERED·PERSON_UPDATED·PERSON_DEACTIVATED·DEFAULT_ASSIGNEE_CHANGED, #90 합의로 ACTION_ITEM_STATUS_CHANGED·SCHEDULE_CONFIRMED·SCHEDULE_CANCELLED, 2026-11-09 최윤지 동의로 EVIDENCE_PRECHECKED 추가). 새 이벤트가 필요하면 contracts §6.1을 먼저 고칩니다.
- `payload`에는 UUID, 날짜, Enum, dataclass(DocRef 등), dict, list를 넣을 수 있습니다. JSON으로 바꿀 수 없는 값은 문자열로 대충 바꾸지 않고 오류를 냅니다.
- `role` 값 목록은 아직 TBD라 빈 값만 막습니다.

## 2. 조회하기

```python
from app.governance.audit_trail import list_events

events = list_events(s, audit_session_id=session_id, event_types=[EventType.RELEASE_APPROVED], limit=50, offset=0)
```

- 기록된 순서(오래된 것부터)로 돌려줍니다.
- 필터: 세션, 대상 종류·ID, 이벤트 종류
- `limit`은 1~500

## 3. 고칠 수 없습니다

- DB 트리거가 `audit_events`의 UPDATE·DELETE·TRUNCATE를 거부합니다 (append-only, contracts §6.3).
- 잘못 기록했으면 정정 이벤트를 **추가**해야 합니다. 정정 이벤트 이름은 아직 contracts에 없어 TBD입니다.

## API로 조회하기 (Command Center 등)

`GET /api/v1/audit-events` — 읽기 전용입니다. 기록을 만들거나 바꾸는 API 경로는 없습니다. 기록은 각 업무 처리 안에서 `record_event`로만 남습니다 (append-only, contracts §6.3).

| 쿼리 | 설명 |
|---|---|
| `audit_session_id` | 감사 세션 |
| `entity_type`, `entity_id` | 대상 (예: `action_item`, `release_approval`) |
| `event_type` | 여러 번 줄 수 있음. contracts §6.1에 없는 이름은 422 |
| `order` | `newest`(기본) · `oldest` |
| `limit`, `offset` | 1~500, 0 이상 (아니면 422) |

응답은 contracts §2 목록 형식 `{items, total, limit, offset}`입니다. 항목 하나는 `{id, event_type, actor{actor_id, role, department_code}, audit_session_id, entity_type, entity_id, payload, occurred_at}`입니다.

- 함수: `list_events(..., newest_first=)`, `count_events(...)` (같은 조건의 전체 건수)
- 역할별 조회 권한은 역할 값이 TBD라 아직 검사하지 않습니다.

