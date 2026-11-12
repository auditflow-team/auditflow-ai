# ACL — 사내 문서 열람 범위 (담당: 신예림)

> **2026-11-12 팀 합의로 정책 변경 — 사람별 열람 권한표 삭제 ([ADR-014](architecture-decisions.md#adr-014-사내-문서-열람-acl-삭제--외부-공개는-release-gate만)).**
> 문서는 사내 모든 직원이 검색·열람합니다. 막는 것은 빈 요청 주체와 ADMIN(§1)뿐이고, 등록·활성 확인은 모든 API의 `get_actor`가 먼저 합니다.
> 함수 이름·모양은 그대로라 검색·증빙·PDF 열람·미리 검사·티켓 조회 코드는 바뀌지 않았습니다. 외부 공개(제시·ZIP)는 Release Gate가 그대로 판정합니다.
> 아래 §1~§3은 **이전 정책 기록**입니다 (MOCK 권한표 `MOCK_SEARCH_GRANTS`는 코드에서 삭제).

> 코드: `backend/app/governance/acl.py` · 테스트: `tests/backend/db/test_acl_with_db.py`
> 계약: [contracts §5-A 권한](contracts.md) — 함수 형식 PROPOSED (2026-11-06 최윤지·신예림 합의), 사용자별 권한 정책 TBD

## 1. 인터페이스

```python
search_allowed_document_ids(session, actor: ActorContext, action_item: ActionItem) -> frozenset[uuid.UUID]
```

검색 서비스(최윤지, `app.search.service.AclProvider`)가 검색할 때마다 호출합니다. 돌려준 ID 밖의 문서는 검색 결과(제목·스니펫 포함)에 나오지 않아야 합니다.

| 상황 | 결과 |
|---|---|
| 등록된 사용자 | 그 사용자에게 허용한 공개 등급의 문서 ID |
| 등록됐지만 허용 등급이 없음 | 빈 `frozenset` (검색 API는 빈 `hits`) |
| 등록되지 않은 사용자, 빈 `actor_id` | `AclDenied` (검색 API는 403). 빈 결과로 바꾸지 않음 |
| 권한 표에 모르는 공개 등급 | `AclDenied` (표 작성 실수를 조용히 넘기지 않음) |
| `action_item`이 없음 | `AclDenied` |

## 2. 판정 원칙

- **기본 거부.** 명시적으로 등록한 사용자에게, 명시한 공개 등급(`documents.disclosure_class`)의 문서만 허용합니다. 공개 등급이 비어 있거나 모르는 값인 문서는 어느 사용자에게도 나오지 않습니다.
- 담당 부서·부서 매핑·역할 값(§1)으로 넓히거나 좁히지 않습니다 (contracts §5-A). 같은 사용자는 어떤 역할로 요청해도 같은 범위입니다.
- 읽기만 합니다. Audit Trail 기록은 검색 서비스의 `SEARCH_EXECUTED`가 맡습니다.
- **검색 허용 ≠ 외부 공개 허용.** 외부 공개(ZIP, Front Room 제시)는 Release Gate가 요청마다 다시 판정합니다.

## 3. [MOCK] 테스트 사용자 표

사용자별 권한 정책이 정해지지 않아(TBD), 명시적으로 등록한 테스트 사용자로만 검증합니다 (최윤지 요청: 내부 인원 전체에 3등급을 다 열지 않음).

| `actor_id` | 허용 공개 등급 | 용도 |
|---|---|---|
| 시연 인원 9명: `qa-1`, `qa-2`, `val-1`, `val-2`, `prd-1`, `prd-2`, `scribe-1`, `lead-1`, `head-1` (people 시드, 유수환) | 감사 공개 가능 · 제한 공개 · 내부 참고 전용 | 시연. 함정 문서도 검색돼야 Rule Engine·Release Gate가 막는 장면을 보여줄 수 있음 (2026-11-06 세 명 합의) |
| `demo-user` | 감사 공개 가능 · 제한 공개 · 내부 참고 전용 | 테스트용 |
| `demo-limited` | 감사 공개 가능 | 권한 차이(일부 허용) 검증용 — 유지 (최윤지 요청) |

`admin-1`(`ADMIN`)은 문서 권한이 없어 이 표에 넣지 않습니다. 표에 없는 사용자는 `AclDenied`(403)입니다.

실제 정책이 정해지면 이 표만 바꾸고 함수 모양은 유지합니다.

## 4. 테스트

`pytest tests/backend/db/test_acl_with_db.py` — 9개. 뮤테이션 4개(미등록 사용자를 빈 결과로 처리, 공개 등급 필터 끔, 모르는 등급 허용, Action Item 없음 허용) 모두 잡힘.

## 5. 문서 파일 내부 열람 API

> 코드: `backend/app/governance/file_access.py`, 라우터 `backend/app/api/governance.py` · 테스트: `tests/backend/api/test_document_file_api.py`
> 계약: contracts §3 "문서 파일 열람"(경로 PROPOSED), §6.1 `DOCUMENT_VIEWED`·`ACCESS_DENIED`

Back Room에서 PDF를 띄워 보는 **내부 열람**입니다. 외부 공개가 아니므로 공개 승인은 보지 않고, 위 검색 ACL과 같은 범위로 판정합니다. Front Room에서 감독관에게 보여주는 것은 '문서 제시' API(§5-G, 별도)이고, 거기서는 Release Gate를 다시 판정합니다.

```
GET /api/v1/documents/{document_id}/file?action_item_id=<UUID>&version=<str>&sha256=<64자>
헤더: X-Actor-Id, X-Actor-Role (MOCK, api.md §5)
```

판정 순서 — 앞에서 막히면 뒤는 보지 않습니다. 2·4에서 막히면 `ACCESS_DENIED` 이벤트를 **commit한 뒤** 응답합니다.

| 순서 | 확인 | 실패 시 |
|---|---|---|
| 1 | 요청 주체 헤더 | 403 `ACCESS_DENIED` |
| 2 | 검색 권한이 있는 사용자 — **아무것도 조회하기 전에** 확인 | 403 `ACCESS_DENIED`, `reason: ACTOR_NOT_REGISTERED` |
| 3 | Action Item이 있음 (2를 통과한 사용자에게만 알려줌) | 404 `NOT_FOUND` |
| 4 | 문서가 허용 범위 안. **없는 문서도 범위 밖과 같은 403** — 존재 여부·버전·해시 일치 여부를 알려주지 않음 (2026-11-06 최윤지 지적으로 수정) | 403 `ACCESS_DENIED`, `reason: OUTSIDE_ACL_SCOPE` |
| 5 | 요청 버전·해시 = 등록 값 | 409 `VERSION_MISMATCH` / `HASH_MISMATCH` |
| 6 | 파일 저장 위치 `DOCUMENT_STORAGE_PATH` 설정 | 503 `FILE_UNAVAILABLE` (`reason: FILE_STORE_NOT_CONFIGURED`) — contracts §2 |
| 7 | 파일이 저장 폴더 안에 있음(`../` 차단), 실제 바이트 해시 = 등록 해시 | 404 `NOT_FOUND` / 409 `HASH_MISMATCH` |
| 8 | `DOCUMENT_VIEWED` 기록(`purpose: INTERNAL_VIEW`, DocRef, Action Item) | — |

성공 응답: `200 application/pdf`, **해시를 확인한 그 바이트**를 그대로 보냄. `Content-Disposition: inline`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`. 기록은 바이트를 보내기 전에 commit됩니다 (TransactionalRoute).

테스트 12개. 뮤테이션 6개(ACL 범위 무시, 거부 기록 commit 안 함, 실제 파일 해시 확인 끔, 폴더 밖 경로 허용, 열람 기록 안 함, 요청 해시 확인 끔) 모두 잡힘. 실제 더미 DOC-041로 uvicorn 확인: 허용 200(받은 파일 해시 일치), 미등록 403, 헤더 없음 403, 옛 버전 409.

### 5-1. 증빙 선택·제출도 같은 검색 ACL (2026-11-09)

증빙을 제출하면 본문 검사(Context Checker) 결과 메시지에 **본문 일부(근거 문장)**가 들어가 응답과 `VALIDATION_RUN`에 남습니다. 그래서 볼 수 없는 문서의 본문이 증빙 경로로 새지 않도록, 미리 검사·파일 열람과 같은 규칙을 증빙에도 적용합니다 (`app.governance.evidence`).

| 언제 | 확인 | 실패 시 |
|---|---|---|
| 선택(`select_evidence`, `POST /action-items/{id}/evidence`) | ① ADMIN이 아니고 검색 권한이 등록된 사용자 — Action Item 조회 **전에** ② 고른 문서가 그 사람의 검색 허용 범위 안. **없는 문서도 같은 403** | 403 `ACCESS_DENIED`, `reason: NO_DOCUMENT_ACCESS` / `OUTSIDE_ACL_SCOPE` |
| 제출(`submit_evidence`) | 같은 ①, 그리고 선택된 증빙 **전부**가 제출하는 사람의 허용 범위 안 (선택 뒤 권한이 바뀌었거나 다른 사람이 제출하는 경우) | 같은 403, 아무것도 바뀌지 않음 |

제외(`exclude_evidence`)는 본문을 보여 주지 않아 추가 확인을 하지 않습니다.

**조회 응답의 근거 문장 가리기** (2026-11-09): 본문 검사로 생긴 Error Ticket의 `message`에도 본문 일부가 들어갑니다. `GET /error-tickets`, `GET /action-items/{id}/evidence`(열린 티켓), `GET /audit-sessions/{id}/qa-review`(경고 티켓)는 요청한 사람의 검색 허용 범위 밖 문서에 걸린 티켓의 `message`만 "검색 허용 범위 밖 문서라 근거 문장을 표시하지 않습니다"로 바꿔 보냅니다 (`queries.redact_tickets`, `acl.readable_document_ids`). 오류 코드·상태 등 나머지 칸과 문서 없는 티켓은 그대로입니다. Audit Trail 기록(`VALIDATION_RUN`·티켓 이벤트)에는 원래 본문 문장을 넣지 않습니다.

## 6. 공통 요청 주체 확인

> 코드: `backend/app/governance/actor_check.py` · 테스트: `tests/backend/db/test_actor_check_with_db.py`
> 계약: contracts §1, [제안 문서](proposal-people-registry.md) §3 (2026-11-06 합의)

| 함수 | 확인 | 실패 시 (`ActorRejected.reason`) |
|---|---|---|
| `verify_actor(session, actor) -> Person` | 역할이 contracts §1 값인지 → 인원 등록표(`people`)에 있는지 → 활성인지 → 요청 `role`이 그 사람의 등록 역할에 있는지 | `UNKNOWN_ROLE` · `NOT_REGISTERED` · `INACTIVE` · `ROLE_NOT_REGISTERED` |
| `ensure_document_access(actor)` | 문서 열람·제시·검색 권한이 있는 역할인지. `ADMIN`은 없음 (MVP는 ADMIN 외 역할 제한 없음, 유수환 제안) | `NO_DOCUMENT_ACCESS` |
| `require_role(actor, role)` | 업무별 최소 역할 검사. 공개 승인·무효화는 `QA`만 (`release_gate`) | `ROLE_NOT_ALLOWED` |
| `ensure_item_reviewer(reviewer_id, actor)` | 책임자 검토(`QA_REVIEW`) 결정은 그 Action Item의 `reviewer_id`만 (`state_machine.decide_review`, P6) | `NOT_ITEM_REVIEWER` |
| `ensure_item_assignee(assignee_id, actor)` | 담당자 '문제 보고'(OTHER 티켓)는 그 Action Item의 `assignee_id`만 (`state_machine.report_assignee_problem`, 2026-11-09 유수환 제안) | `NOT_ITEM_ASSIGNEE` |

- 부서는 요청 헤더가 아니라 등록표 값(`Person.department_code`)을 씁니다.
- 검색 허용 범위(§1~§3)는 이 확인을 통과한 뒤 따로 계산합니다. 역할로 범위를 넓히지 않습니다.

**모든 API에 연결했습니다** — `app.api.deps.get_actor`가 `verify_actor`를 부릅니다 ([api.md §5](api.md#5-요청-주체-헤더는-mock-확인은-실제)). 순서는 합의대로 시연 인원 시드(#72) → 검색 허용 등급(#71) → 화면 역할 전환(#78) → 연결.
- 문서 열람·제시·미리 검사는 `ensure_document_access`로 ADMIN을 조회 전에 403 처리합니다. 검색은 ADMIN이 검색 허용 표에 없어 403입니다.
- 역할별 업무 권한(책임자 확인은 `reviewer_id`만, QA 최종 검토는 담당자·책임자와 다른 QA 등)은 새 검토 흐름(유수환 문서 PR) 반영 때 상태 머신에 넣습니다.

테스트 10개. 뮤테이션 4개(비활성 허용, 등록 역할 대조 끔, 모르는 역할 허용, ADMIN 문서 차단 끔) 모두 잡힘.
