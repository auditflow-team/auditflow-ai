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

| 함수 | 하는 일 | 기록 이벤트 |
|---|---|---|
| `approve_release(s, audit_session_id=, document=DocRef, actor=, comment=)` | DocRef 하나를 이 세션에서 공개 승인합니다 | `RELEASE_APPROVED` |
| `revoke_release_approval(s, approval_id, actor=, reason=)` | 승인을 무효화합니다. 행은 남기고 `REVOKED`로 바꿉니다 | `RELEASE_APPROVAL_REVOKED` |

승인·무효화 요청이 아래에 해당하면 예외를 냅니다. API 단계에서는 각 예외를 HTTP 상태와 오류 코드로 바꿉니다.

| 경우 | 예외 | API에서 (제안) |
|---|---|---|
| 요청 해시 ≠ 등록 해시, 또는 등록 해시가 없음 | `HashMismatch` | 409 `HASH_MISMATCH` (contracts §3.2) |
| 요청 버전 ≠ 등록 버전 | `VersionMismatch` | 409 `VERSION_MISMATCH` |
| 같은 DocRef가 이미 ACTIVE 승인 상태 | `InvalidStateTransition` | 409 `INVALID_STATE_TRANSITION` |
| 이미 무효화된 승인을 다시 무효화 | `InvalidStateTransition` | 409 `INVALID_STATE_TRANSITION` |
| 무효화 사유가 빈 값 | `ReleaseError` | 422 |
| 감사 세션, 문서, 승인이 없음 | `NotFound` | 404 |

- 승인 기록은 DB 트리거 때문에 삭제할 수 없습니다. 무효화한 뒤 다시 승인하면 새 행이 생깁니다.
- 무효화하면 그 이후의 모든 Gate 판정에서 해당 문서가 빠집니다 (contracts §7-6).

## 4. 아직 정하지 않은 것 (TBD / 미구현)

| 항목 | 현재 | 정해야 할 것 |
|---|---|---|
| ACL | **임시 규칙**: `disclosure_class == AUDIT_DISCLOSABLE`인 문서만 통과합니다. 역할은 보지 않습니다. `acl=` 인자로 다른 규칙을 넣을 수 있습니다. | 역할 값 목록(contracts §1 TBD)을 정한 뒤 ACL 모듈에서 역할별 규칙을 추가합니다. |
| 승인자 역할 확인 | 하지 않습니다 (역할 값이 TBD이기 때문) | QA 역할만 승인할 수 있게 할지 정합니다. API 단계에서 추가합니다. |
| 승인 전제 조건 | 사내 승인상태(`approval_status`)나 Action Item 상태를 보지 않습니다 | 사내 미승인 문서(초안·검토중)의 공개 승인을 막을지 팀이 합의해야 합니다. |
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
