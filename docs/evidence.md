# 증빙 선택·제출·검증 사용법 (초안)

담당: 신예림 · 상태: **초안** · 코드: `backend/app/governance/evidence.py`

contracts [§5-B](contracts.md#b-검색-결과--rule-engine)와 [§6.1](contracts.md#61-반드시-기록할-이벤트--대상-confirmed--이벤트-이름-proposed)의 증빙·검증 이벤트를 구현합니다. 검색 결과는 증빙 **후보**일 뿐이고, 이 모듈로 선택해 제출한 문서만 검증합니다.

## 1. 함수

| 함수 | 하는 일 | 기록 이벤트 |
|---|---|---|
| `select_evidence(s, action_item_id, DocRef, actor=, attached_manually=False)` | 문서 버전 하나를 증빙으로 고릅니다. Action Item이 `ASSIGNED`면 `COLLECTING`으로 옮깁니다. 제외했던 문서는 같은 행을 되살립니다. **검색 허용 범위 밖·없는 문서는 같은 403** (제출 때도 다시 확인, [acl.md §5-1](acl.md#5-1-증빙-선택제출도-같은-검색-acl-2026-11-09)) | `EVIDENCE_SELECTED` (직접 첨부면 `EVIDENCE_ATTACHED`) |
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

## 3. 화면 (Back Room 증빙 · 검증 패널)

`frontend/src/features/evidence/`의 `EvidencePanel`이 Back Room 틀(유수환)의 `evidencePanel` 슬롯에 들어갑니다.

**2026-11-13 Back Room 작업 창은 단계별 화면(`EvidencePanel view=…`)을 씁니다** (화면 피드백, 팀 확인). 고른 Action Item 하나만 보여 주고, 규칙 검증(Rule Engine·Context Checker)은 서버에서 그대로 돌지만 화면에는 결과 상세(규칙 ID·규칙 버전·검증 통과 여부)를 내지 않습니다 — 막히면 Error 목록으로만 보냅니다. Top 5의 미리 검사 배지도 뺐습니다.

작업 창 위에 **단계 탭 ① 증빙 · ② Error · ③ QA 검토**가 있고, 처음에는 그 건의 지금 단계 탭이 열립니다 (`EvidencePanel view`).

| 탭 (`view`) | 보이는 것 | API |
|---|---|---|
| ① 증빙 `evidence` | (수집 중이면) 관련 문서 Top 5 [제출] = 증빙 선택 + 제출 한 번에 · 제출한 증빙(빼기, "이 문서들로 다시 제출") | `POST /action-items/{id}/evidence`, `.../submit`, `.../exclude` |
| ② Error `error` | 그 건의 열린 오류(사람이 만든 오류는 [수정 완료] 하나, 규칙 오류는 다시 제출하면 자동 재검증) · **오류 등록**(사유 7가지 중 1개 → 등록하면 Back Room Error 목록의 그 티켓으로 이동, 부서 자동 배정) | `GET /error-tickets`, `POST /error-tickets/{id}/status`, `POST /action-items/{id}/error-tickets` |
| ③ QA 검토 `qa` | 검토 대기면 그 건의 책임자 승인·반려(사유 7가지 중 1개), 감사 대기면 문서별 공개 승인·무효화(QA) · 제출한 증빙 | `GET /audit-sessions/{id}/qa-review`(`?include_ready=true`), `POST .../qa-decision`, `POST /release-approvals`, `.../revoke` |

`GET /audit-sessions/{id}/qa-review`의 `include_ready=true`(2026-11-13 추가, 기본 false)는 감사 대기(AUDIT_READY) 건도 함께 돌려줍니다. 응답 형식은 같고, 기본값은 예전과 같아 기존 호출은 바뀌지 않습니다. 공개 승인 화면이 감사 대기 건의 문서별 공개 승인 상태를 보여 주려고 씁니다.

각 항목의 `qa_approved`(2026-11-16 추가, bool)는 **그 건의 QA 승인 여부**입니다 — `qa_check.is_qa_approved`와 같은 조건(감사 대기 + 그 건의 QA 승인 기록 + 제출 증빙 모두 공개 승인). `release_status`(문서별 공개 승인)와 다릅니다: 같은 문서를 다른 건이 QA 승인하면 문서는 `ACTIVE`여도 이 건은 `false`일 수 있습니다. QA 검토 패널은 이 값으로 'QA 승인됨'과 버튼 잠금을 정합니다(예전에는 문서 공개 승인으로 추정해, 다른 건의 승인으로 이 건의 QA 결정 버튼까지 잠겼음 — 테스터1 시나리오 8-4). 필드 추가만이라 기존 호출은 바뀌지 않습니다.

**담당자 [제출]과 반려 오류 (2026-11-16)**: 책임자 반려·QA Fail·문제 보고로 생긴 사람이 만든 오류(`OTHER`)는 고쳤다는 표시(`RECHECK`)를 사람이 해야 합니다(contracts §4.3, 서버가 자동으로 바꾸지 않음). 화면의 [제출]은 Action Item [증빙] 탭이든 Error 탭이든 `api.submitMarkingFixes`로 그 건의 '수정 중'(`FIX_IN_PROGRESS`) `OTHER` 오류를 먼저 `RECHECK`로 바꾼 뒤 제출합니다. 예전에는 Error 탭만 이렇게 해서, [증빙] 탭에서 제출하면 '보완 중'에 머물렀습니다(테스터1 시나리오 F3). 서버 동작·API는 바뀌지 않았습니다.

`view` 없이 쓰면 아래 예전 3탭 패널입니다 (검색 패널 "후보로 보내기" 연동 테스트·live 확인용).

| 탭 | 하는 일 | API |
|---|---|---|
| 증빙 | 후보(검색 패널이 보낸 것) → 선택·제외(사유) → 제출하고 검증 → 결과(차단·경고, 근거 문장) | `GET·POST /action-items/{id}/evidence`, `.../exclude`, `.../submit` |
| 오류 목록 | Error Ticket 상태 변경 (부서 배정 → 수정 중 → 재검증 요청, 무효 종결은 사유 필요). **👤 문제 보고**: 고른 Action Item에 사유(필수)와 관련 문서(선택, 선택한 증빙 중)를 적어 OTHER 티켓을 만듦 — 제출 전(ASSIGNED·COLLECTING)에만 버튼이 켜지고, 그 건의 담당자인지·문서 권한은 서버가 판단. 사람이 만든 티켓은 만든 단계·사람과 사유를 보여 줌 | `GET /error-tickets`, `POST /error-tickets/{id}/status`, `POST /action-items/{id}/error-tickets` |
| QA 검토 | QA 승인·반려(사유), 문서 버전별 공개 승인·무효화 | `GET /audit-sessions/{id}/qa-review`, `POST .../qa-decision`, `POST /release-approvals`, `.../revoke` |

- **증빙 후보는 Back Room context의 `candidates`를 읽습니다** (contracts §5-E, 2026-11-06 세 명 합의). 검색 패널이 "후보로 보내기"로 `addCandidate`한 것만 후보가 됩니다.
  - 후보는 검색 점수 순으로 보여 주며, 점수는 표시용입니다. "선택"할 때는 DocRef만 서버로 보냅니다.
  - 등록 전 후보는 "빼기"(`removeCandidate`)로 목록에서만 뺍니다. 등록된 증빙은 "제외"(사유 필수, `EVIDENCE_EXCLUDED`)로 뺍니다.
  - "선택한 증빙"의 이름은 서버 응답의 `title`(문서 제목, 표시용)로 보여 줍니다. Action Item을 바꾸면 후보 목록은 비워지지만, 선택한 증빙의 이름은 그대로 보입니다.
  - Action Item을 바꾸면 증빙 탭의 화면 상태(검증 결과 등)를 초기화합니다.
- 판정은 모두 서버가 합니다. 화면은 결과를 보여 주기만 합니다.
- "통과"인데 이전 오류 티켓이 재검증 요청 전이면 QA로 넘어가지 않습니다. 화면이 그 이유를 안내합니다.
- QA 승인(대응 준비 완료)과 외부 공개 승인은 따로 표시합니다 (contracts §4.4).
- **MOCK (`USE_MOCK`, 유수환 mocks 설정을 따름):**
  - 검색 결과와 "후보로 보내기"는 검색 패널(최윤지, #56)이 맡습니다. 증빙 패널에는 검색 결과 목록이 없습니다 (역할 분리, 2026-11-06 최윤지·신예림 합의). 검색 패널의 MOCK 검색 결과는 `features/evidence/api.ts`의 `listMockSearchResults`를 씁니다(실제 검색 API 연결 전까지).
  - 문서별 판정은 실제 Rule Engine·Context Checker 결과를 `backend/scripts/export_evidence_mock.py`로 내보낸 `mockData.ts`를 씁니다. 판정 규칙을 TypeScript로 다시 만들지 않습니다.
  - MOCK의 Action Item 상태 변경은 왼쪽 목록(유수환 MOCK)에 반영되지 않습니다. 실제 API 연결 때 해소됩니다.
- 요청 주체는 화면 context의 actor를 `X-Actor-*` 헤더로 보냅니다 (MOCK, contracts §1 TBD).

## 4. 아직 정하지 않은 것 (TBD / 미구현)

| 항목 | 현재 |
|---|---|
| 선택할 때의 ACL 검사 (contracts §5-B 권한) | 하지 않습니다. 역할 값이 TBD이기 때문입니다. 외부 공개는 Release Gate가 따로 막습니다. |
| 티켓 담당 부서 자동 지정 | 하지 않습니다. 담당자가 `ASSIGNED`로 옮길 때 부서를 지정합니다. |
| HTTP API | 아직 없습니다. FastAPI 앱이 생기면 `/api/v1/action-items/{id}/evidence...`로 연결합니다. |

## 미리 검사 API

> 코드: `backend/app/governance/precheck.py`, 라우터 `backend/app/api/governance.py` · 테스트: `tests/backend/api/test_precheck_api.py`, `tests/backend/db/test_release_safety_e2e.py`
> 상태: **CONFIRMED** — 2026-11-06 최윤지·유수환·신예림 방향 합의, 2026-11-11 계약 확정 (contracts.md §5-I). 사용처: 검색 패널 Top 5 카드 배지(최윤지)

**최종 판정이 아닙니다.** Action Item 상태·증빙 선택·Error Ticket·공개 승인을 바꾸지 않습니다. 최종 판정은 '제출하고 검증'에서만 하고 그때 `VALIDATION_RUN`으로 기록합니다. 미리 검사는 **실행했다는 사실만** `EVIDENCE_PRECHECKED` 1건(호출 1번에 1건, 판정 코드만, 본문 일부 없음)으로 남깁니다 (2026-11-09 최윤지 동의, contracts §6.1). 권한 거부·입력 오류는 기록하지 않습니다.

```
POST /api/v1/action-items/{action_item_id}/evidence/precheck
헤더: X-Actor-Id, X-Actor-Role (MOCK)
요청: { "documents": [ DocRef, ... ] }      1~10건, DocRef 중복 금지, 모르는 필드(검색 점수 등) 422
```

응답 200:

```json
{
  "action_item_id": "…",
  "final": false,
  "rule_set_version": "2026.11.05-matrix-v1",
  "reference_date": "2026-11-05",
  "context_rule_set_version": "2026.11.05-context-draft",
  "context_check_status": "RUN",
  "checked_at": "2026-11-06T06:20:00Z",
  "results": [
    { "document": { "document_id": "…", "version": "v1.0", "sha256": "…" },
      "verdict": "BLOCKING",
      "findings": [ { "error_code": "UNAPPROVED", "severity": "BLOCKING", "rule_id": "APR-01", "document": { … }, "message": "…" } ] }
  ]
}
```

- `results`는 요청 순서 그대로. `verdict`: `BLOCKING`(막는 오류) · `WARNING`(경고만) · `CLEAR`(이 검사에서 걸린 것 없음).
- 검사 범위: 문서 하나씩 보는 규칙(승인·범위·버전·해시·공개 제한·효력일)과 본문 누락 검사(Context Checker). **필수 증빙(REQ)은 묶음 판정이라 하지 않습니다.**
- `reference_date`는 판정 기준일(감사일)입니다. 과거 시점을 묻는 질문의 정답 문서도 감사일 기준으로는 `WRONG_VERSION`일 수 있어, 배지는 이 날짜로 "감사일 기준" 판정임을 밝힙니다(문구 "감사일 기준 최신본 아님", 2026-11-11 확정). `context_rule_set_version`은 본문 검사 규칙 버전입니다. 두 칸 모두 `EVIDENCE_PRECHECKED`에도 남습니다 (2026-11-11 추가, 기존 칸은 그대로).
- `context_check_status`가 `NOT_CONNECTED`면 본문 검사를 하지 않은 것입니다. 이때 `CLEAR`는 본문 확인 없이 나온 결과입니다 (화면이 표시, 최윤지).

| 상황 | 응답 |
|---|---|
| 문서 0건·11건 이상·중복, 모르는 필드 | 422 `VALIDATION_ERROR` |
| `ADMIN`, 검색 권한이 없는 사용자 — **Action Item·문서를 조회하기 전에** 확인 | 403 (`NO_DOCUMENT_ACCESS` / `OUTSIDE_ACL_SCOPE`). 권한 없는 사용자에게 Action Item 존재 여부(404)를 알려주지 않음 (2026-11-06 최윤지 지적으로 수정) |
| Action Item 없음 (권한 있는 사용자) | 404 |
| Action Item이 `ASSIGNED`·`COLLECTING`이 아님 (검색 API와 같은 조건) | 409 `INVALID_STATE_TRANSITION` |
| `ADMIN` | 403 `ACCESS_DENIED`, `reason: NO_DOCUMENT_ACCESS` |
| 검색 허용 범위 밖이거나 **없는** 문서가 하나라도 있음 | 403 `ACCESS_DENIED`, `reason: OUTSIDE_ACL_SCOPE`. 어느 문서인지·존재하는지 알려주지 않음. **버전·해시 판정보다 먼저** 확인 (최윤지 요청) |
| 등록된(허용 범위 안) 문서의 버전·해시가 다름 | 오류가 아니라 결과의 `WRONG_VERSION` |

- 판정은 최종 검증과 같은 규칙을 씁니다. 그래서 `VER-04`(같은 문서번호의 더 최신 버전) 메시지에는 그 최신 버전의 **버전 표기**가 나옵니다. 문서 ID·제목·본문은 나오지 않습니다.
- 공통 요청 주체 확인(acl.md §6)은 다른 API와 함께 연결합니다.
- 화면 문구 제안: "미리 검사: 막는 오류" / "미리 검사: 확인 필요" / "미리 검사: 걸린 항목 없음". "적격·통과·승인"은 쓰지 않습니다. API 오류(403·404·409·422·503)는 BLOCKING이 아니라 "미리 검사 불가"로 표시 (최윤지).

테스트: API 12개. 뮤테이션 5개(ACL 범위 확인 끔, ADMIN 차단 끔, 상태 조건 끔, 본문 검사 결과 누락, 중복 허용) 모두 잡힘. 실제 더미 109건 + 실제 파서: 미리 검사 BLOCKING = 정답 라벨 FAIL 23건과 정확히 일치, 상태·티켓 변화 없음.
