# Release Gate · QA 공개 승인 사용법 (초안)

담당: 신예림 · 상태: **초안** · 코드: `backend/app/governance/release_gate.py`

이 문서는 contracts [§3.2](contracts.md#32-공개-승인), [§5-C](contracts.md#c-release-gate--zip-export), [§7](contracts.md#7-release-gate--zip-export-연동-조건)을 구현한 코드의 사용법입니다. 외부로 나가는 모든 경로는 `evaluate_release_gate()`를 거칩니다.

## 1. ZIP Export에서 호출하기 (유수환)

```python
from app.governance.release_gate import DocRef, evaluate_release_gate

with Session(engine) as s, s.begin():
    result = evaluate_release_gate(
        s,
        audit_session_id=session_id,
        candidates=[DocRef(doc_id, "v1.0", sha256), ...],
        actor=actor,                 # ActorContext
        files_dir=Path("..."),       # 주면 실제 파일 해시까지 확인 (선택)
    )
    # result.allowed  → ZIP에 넣을 DocRef만
    # result.excluded → DocRef + reason_code (ZIP에 본문·미리보기·파일명 모두 넣지 않음)
```

- **다운로드 요청마다 다시 호출합니다.** 결과를 저장해 두었다가 재사용하지 않습니다. (CONFIRMED)
- ZIP Export 쪽에서 공개 여부를 따로 판단하지 않습니다. (CONFIRMED)
- 호출할 때마다 `RELEASE_GATE_EVALUATED` 이벤트가 같은 트랜잭션에 기록됩니다. 이 이벤트의 payload에는 allowed, excluded, 사유, 파일 해시 확인 여부가 들어갑니다. commit은 호출자가 합니다.
- `allowed`가 비어 있을 때 409 `NOTHING_TO_EXPORT`를 반환하는 것은 ZIP Export API가 맡습니다. (contracts §7-9, PROPOSED)

## 2. 판정 순서

문서마다 위에서부터 차례로 확인합니다. 처음 걸린 사유 하나로 제외합니다.

| 순서 | 확인 | 걸리면 |
|---|---|---|
| 1 | 등록된 문서인가 | `NOT_APPROVED` |
| 2 | ACL (아래 §4) | `ACL_DENIED` |
| 3 | 요청 버전 = 등록 버전 | `VERSION_MISMATCH` |
| 4 | 요청 해시 = 등록 해시 (등록 해시가 없으면 불통과) | `HASH_MISMATCH` |
| 5 | `files_dir`를 준 경우: 실제 파일 해시 = 등록 해시 (파일이 없어도 불통과) | `HASH_MISMATCH` |
| 6 | 이 감사 세션에 **같은 DocRef(ID·버전·해시)** 의 ACTIVE 승인이 있는가 | 같은 DocRef 승인이 모두 무효화됐으면 `APPROVAL_REVOKED`, 그 밖에는 `NOT_APPROVED` |

- ACL을 승인 여부보다 먼저 확인합니다. 권한이 없는 사람에게는 승인 상태도 알려 주지 않습니다.
- 파일이 바뀌어 다시 시드되면 등록 해시가 바뀝니다. 그러면 옛 해시로 받은 승인은 새 파일에 적용되지 않습니다 (contracts §7-1).
- 다른 감사 세션에서 받은 승인은 인정하지 않습니다.
- 다음 값은 판정에 **쓰지 않습니다**: 검색 점수, Rule Engine 결과, Action Item의 `AUDIT_READY`. (contracts §0-6, §4.4)

## 3. QA 공개 승인 · 무효화

**QA 역할만** 할 수 있습니다 (contracts §5-G, ADR-011 MVP 최소 역할 검사). 다른 역할이면 `ActorRejected(ROLE_NOT_ALLOWED)` → 403 `ACCESS_DENIED`. 함수 안에서 검사하므로 API가 아닌 호출도 같습니다.

| 함수 | 하는 일 | 기록 이벤트 |
|---|---|---|
| `approve_release(s, audit_session_id=, document=DocRef, actor=, comment=)` | DocRef 하나를 이 세션에서 공개 승인합니다. **종료된 감사 세션이면 거부**(409, contracts §3.5) | `RELEASE_APPROVED` |
| `revoke_release_approval(s, approval_id, actor=, reason=)` | 승인을 무효화합니다. 행은 남기고 `REVOKED`로 바꿉니다. 감사 종료 뒤에도 허용(안전을 높이는 동작) | `RELEASE_APPROVAL_REVOKED` |

승인·무효화 요청이 아래에 해당하면 예외를 냅니다. API 단계에서는 각 예외를 HTTP 상태와 오류 코드로 바꿉니다.

| 경우 | 예외 | API에서 (제안) |
|---|---|---|
| 요청 해시 ≠ 등록 해시, 또는 등록 해시가 없음 | `HashMismatch` | 409 `HASH_MISMATCH` (contracts §3.2) |
| 요청 버전 ≠ 등록 버전 | `VersionMismatch` | 409 `VERSION_MISMATCH` |
| 같은 DocRef가 이미 ACTIVE 승인 상태 | `InvalidStateTransition` | 409 `INVALID_STATE_TRANSITION` |
| 이 세션 Action Item에 이 문서의 열린 BLOCKING Error Ticket이 있음 (조건 A, 2026-11-11 합의) | `OpenBlockingTickets` (`InvalidStateTransition` 하위) | 409 `INVALID_STATE_TRANSITION`, `details: {reason: "OPEN_BLOCKING_TICKETS", error_ticket_ids: [...]}` |
| 이미 무효화된 승인을 다시 무효화 | `InvalidStateTransition` | 409 `INVALID_STATE_TRANSITION` |
| 무효화 사유가 빈 값 | `ReleaseError` | 422 |
| 감사 세션, 문서, 승인이 없음 | `NotFound` | 404 |

- 승인 기록은 DB 트리거 때문에 삭제할 수 없습니다. 무효화한 뒤 다시 승인하면 새 행이 생깁니다.
- 무효화하면 그 이후의 모든 Gate 판정에서 해당 문서가 빠집니다 (contracts §7-6).

**조건 A (2026-11-11 최윤지·유수환·신예림 합의, contracts §3.2)**
- 열린 티켓: `OPEN`·`ASSIGNED`·`FIX_IN_PROGRESS`·`RECHECK` (닫힘 = `RESOLVED`·`REJECTED`). WARNING 티켓, 다른 문서, 문서를 지정하지 않은 티켓, 다른 세션 티켓은 보지 않습니다.
- 티켓에는 문서 ID만 있고 버전·해시가 없어서(contracts §4.3 `document`는 PROPOSED) **버전과 상관없이** 같은 문서의 열린 티켓이면 막습니다(안전 쪽).
- **승인할 때만** 봅니다. 이미 한 승인을 자동으로 무효화하거나 Gate 판정에 티켓을 넣지 않습니다(Gate 판정 순서는 그대로).
- 공개 승인 API의 오류 응답(contracts §3.2)에 `details.reason: OPEN_BLOCKING_TICKETS`가 생겼고, QA 화면(유수환)이 열린 티켓 목록과 바로가기를 보여 줍니다.
- 방어 2겹: E2E `test_qa_mistake_is_still_stopped_by_acl`이 ① 열린 티켓이 있는 공개 제한 문서는 승인 단계에서 막히는지, ② QA가 실수로 티켓을 '유효하지 않음(REJECTED)'으로 닫고 승인까지 해도 Gate가 ACL로 막는지 함께 확인합니다(조건 A 이전에는 ②만 확인).

## 4. 아직 정하지 않은 것 (TBD / 미구현)

| 항목 | 현재 | 정해야 할 것 |
|---|---|---|
| ACL | **임시 규칙**: `disclosure_class == AUDIT_DISCLOSABLE`인 문서만 통과합니다. 역할은 보지 않습니다. `acl=` 인자로 다른 규칙을 넣을 수 있습니다. | 역할 값 목록(contracts §1 TBD)을 정한 뒤 ACL 모듈에서 역할별 규칙을 추가합니다. |
| 승인자 역할 확인 | 하지 않습니다 (역할 값이 TBD이기 때문) | QA 역할만 승인할 수 있게 할지 정합니다. API 단계에서 추가합니다. |
| 승인 전제 조건 | 사내 승인상태(`approval_status`)나 Action Item 상태를 보지 않습니다. 열린 BLOCKING 티켓이 있으면 승인 거부(조건 A, 2026-11-11 합의) | 사내 미승인 문서(초안·검토중)의 공개 승인을 막을지 팀이 합의해야 합니다. |
| 파일 해시 확인 위치 | Release Gate에서 `files_dir`를 주면 확인합니다 | contracts §7-5에서 위치를 확정해야 합니다 (현재 PROPOSED, 제안: Release Gate). |
| 제외 사유 코드 | 5개 (contracts §5-C, PROPOSED) | 확정이 필요합니다. |
| DocRef 타입 | Rule Engine PR(#5)에도 같은 모양의 `DocRef`가 있습니다 | 두 PR이 병합된 뒤 하나로 합칩니다. |
| 무효화 전에 이미 내려받은 ZIP | 처리하지 않습니다 | contracts §7-7 TBD |

## 5. 실제 더미 데이터 시나리오 테스트

`tests/backend/db/test_release_safety_e2e.py`가 더미 109건 전체로 처음부터 끝까지 돌려 봅니다.

> 시드 → 문서마다 증빙 제출·검증 → QA는 절차대로 `QA_REVIEW`에 온 것만 승인 → Release Gate

측정 조건: 2026-11-05, 로컬 PostgreSQL 16, 더미 109건(#13 힌트 제거본), 범위 P-01 · L-2507 · CHG-2507.

| 확인 | 결과 |
|---|---|
| 메타데이터로 잡을 수 있는 FAIL 문서 20건 | 모두 보완(`COLLECTING`)으로 돌아가고, 기대 오류 코드의 BLOCKING 티켓이 생깁니다. 공개 0건 |
| **알려진 공백**: DOC-025·041·078 (첨부·원자료 누락) | 메타데이터만으로는 판정할 수 없어 **공개까지 갑니다**. Context Checker가 생기면 막힐 예정입니다. 테스트가 이 3건을 고정해 두어서, 바뀌면 실패합니다. |
| **실제 파서 연결 시** (`ai/pdf_parser`, PyMuPDF로 109건 파싱) | 위 알려진 공백 3건도 `DOC_MISSING`으로 막혀 **FAIL 23건 공개 0건**. 본문을 못 받은 문서 0건 |
| PASS 문서 86건 | 모두 공개 가능합니다 (과잉 차단 없음, 파서 연결 여부와 무관) |
| QA가 실수로 공개 제한 문서를 승인한 경우 | Gate가 `ACL_DENIED`로 막습니다 |
| 승인 후 파일 변조, 승인 무효화 | 각각 `HASH_MISMATCH`, `APPROVAL_REVOKED`로 빠집니다 |
| 다른 감사 세션의 승인 | 공개되지 않습니다 |

참고: QA가 절차를 무시하고 Rule Engine에서 FAIL인 문서를 승인하면, 공개 구분이 '내부·감사 공개 가능'인 한 Gate는 막지 않습니다. 공개 승인의 전제 조건을 둘지는 §4의 TBD("승인 전제 조건")입니다.

## 6. Front Room 문서 제시 API (contracts §5-G)

> 코드: `backend/app/governance/presentation.py`, 라우터 `backend/app/api/governance.py` · 테스트: `tests/backend/api/test_document_presentation_api.py`, `tests/backend/db/test_release_safety_e2e.py`

Front Room에서 감독관에게 PDF를 보여주는 것도 외부 공개입니다. Front Room 화면(유수환)은 Release Gate를 직접 부르지 않고 이 API만 부릅니다. **요청마다** Release Gate를 다시 판정합니다.

```
GET /api/v1/document-presentations/{document_id}/file?audit_session_id=&action_item_id=&version=&sha256=   (경로 PROPOSED)
헤더: X-Actor-Id, X-Actor-Role (MOCK)
```

| 순서 | 확인 | 실패 시 |
|---|---|---|
| 1 | 요청 주체 헤더 | 403 `ACCESS_DENIED` |
| 2 | Action Item이 있고 요청한 감사 세션의 것 | 404 `NOT_FOUND` / 422 `VALIDATION_ERROR` |
| 3 | Action Item이 `AUDIT_READY` — 합의 (2026-11-06, 유수환) | 409 `INVALID_STATE_TRANSITION` |
| 4 | 문서가 그 Action Item에 **제출된 증빙**(DocRef 일치) — 합의 (2026-11-06, 유수환) | 403, `reason: NOT_SUBMITTED_EVIDENCE` |
| 5 | 파일 저장 위치 `DOCUMENT_STORAGE_PATH` | 503 `FILE_UNAVAILABLE` |
| 6 | Release Gate 재판정(파일 해시 포함, `RELEASE_GATE_EVALUATED` 기록) | 403, `reason` = §5-C 제외 사유(`NOT_APPROVED`, `APPROVAL_REVOKED`, `ACL_DENIED`, `VERSION_MISMATCH`, `HASH_MISMATCH`) |
| 7 | 파일 바이트 해시 재확인 → 그 바이트를 보냄 | 409 `HASH_MISMATCH` (판정과 전송 사이에 파일이 바뀐 경우) |
| 8 | `DOCUMENT_PRESENTED` 기록 (DocRef, Action Item, 보여준 사람) | — |

- 4·6에서 막히면 `ACCESS_DENIED`(`action: DOCUMENT_PRESENT`)와 Gate 판정 기록을 **commit한 뒤** 403을 냅니다.
- 3번은 Front Room 단계인지 보는 것이지 공개 승인이 아닙니다 (`AUDIT_READY ≠ APPROVED_FOR_RELEASE`, §4.4). 공개 여부는 6번이 정합니다.
- 6번은 QA 공개 승인까지 봅니다. 2026-11-12~14에는 제시만 공개 승인을 건너뛰었지만(ADR-015), QA 검토 단계(ADR-018)가 생기며 2026-11-14 다시 승인을 봅니다 (QA 승인 → 일정 → Front Room, contracts §5-G).
- 4번 이유: 응답이 어떤 증빙에 근거하는지 추적되게 하려고, 그 Action Item에 제출한 증빙만 제시합니다.
- 브라우저가 같은 URL을 다시 받으면(새로고침 등) 그때마다 다시 판정하고 다시 기록합니다.
- 내부 열람(`GET /documents/{id}/file`, [acl.md §5](acl.md#5-문서-파일-내부-열람-api))과는 다른 기능입니다. 내부 열람은 공개 승인을 보지 않습니다.

테스트: API 12개. 뮤테이션 7개(Gate 결과 무시, 제출 증빙 확인 끔, AUDIT_READY 확인 끔, 거부 기록 commit 안 함, 제시 기록 안 함, Gate 파일 해시 끔, 세션 일치 확인 끔) 모두 잡힘. 더미 109건 + 실제 파서 E2E: Front Room에서 제시된 문서 = PASS 86건, FAIL 23건은 0건(모두 `AUDIT_READY`에 오지 못해 막힘).
