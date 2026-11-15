# 모듈 간 연결 계약 (Contracts)

세 명이 각자 개발한 모듈이 **서로 연결되는 지점**만 정의합니다.
담당자와 자율 범위는 [ownership.md](ownership.md), 용어는 [glossary.md](glossary.md), 설계 결정 이력은 [architecture-decisions.md](architecture-decisions.md)를 참고합니다.

## 이 문서의 범위

| 공통 계약 (이 문서) — **팀 합의 대상** | 담당자 자율 (이 문서에 없음) |
|---|---|
| API 요청·응답 데이터 구조 | UI/UX와 화면 표시 방식 |
| 모듈 간 입력·출력 데이터 | Frontend 컴포넌트·Props 구조 |
| 공통 식별자, 상태·오류 코드 | 모듈 내부 함수·클래스 구조 |
| 모듈 간 권한·승인·감사 기록 연동 조건 | 검색 알고리즘, Rule Engine의 내부 구현 |
| | 외부에 노출되지 않는 DB 세부 설계 |
| | 호출 방식(함수, HTTP 등)과 내부 이름 |

- 이 문서의 항목은 **모두 다른 담당자에게 영향을 주므로**, 바꾸려면 해당 연결 지점의 제공자·사용자와 합의하고 같은 PR에서 이 문서를 갱신합니다.
- 이 문서에 없는 것은 담당자가 자유롭게 정합니다.
- 표기: **CONFIRMED** 팀 확정 · **PROPOSED** 제안(합의 전) · **TBD** 미결정. 필드명과 경로는 별도 표시가 없으면 **PROPOSED**입니다.
- 아래 데이터 구조는 **주고받는 필드의 계약**입니다. 코드에서 어떤 클래스나 타입으로 표현할지는 담당자가 정합니다.

---

## 0. 업무 요구사항과 안전 규칙

구현 방식과 상관없이 지키는 요구사항입니다. — **CONFIRMED**

1. 합성 데이터 기반 시뮬레이션입니다. 화면과 ZIP Export 결과물에 `SIMULATION / NOT FOR REGULATORY USE`를 표시합니다. 표시 방법은 담당자 자율입니다.
2. 로그인·회원가입 화면은 없습니다.
3. LLM은 **Action Item 추출**과 **색인용 Contextual 문맥 생성**에만 씁니다. 규제 적합성, 공개 승인, QA 판단을 LLM이 결정하지 않습니다.
   - **확장 — PROPOSED (2026-11-11 최윤지 제안, 2026-11-13 신예림·유수환 피드백 반영. 팀 최종 확인 전까지 기능은 기본 비활성):** 내부 직원 검색(§5-J)에 한해 두 가지를 더 허용합니다. ① **질문 라우팅**: 질문이 원하는 출력 형태만 분류(`DOCUMENT_SEARCH` / `EVIDENCE_ANSWER`). ② **근거 기반 사실 답변**: ACL·Scope로 허용된 검색 Top 5 문서의 원문만 근거로, 주장마다 문서·페이지·원문 구절을 인용하고 서버가 인용을 검증. 근거가 없거나 검증에 실패하면 답하지 않음(`NO_EVIDENCE`).
     - **외부 모델 전송:** 외부로 보낼 수 있는 것은 두 가지뿐입니다 — **감사 요청문 → 외부 GPT**(Action Item 추출), **직원 검색 질문 → 외부 Jev**(라우팅). 문서 제목을 포함해 실제·합성 문서의 **본문·청크·검색 근거·인용 구절은 외부로 보내지 않습니다**(내부 열람 권한 ≠ 외부 전송 허용).
     - **근거 답변 모델:** 사내에서 실행하는 **로컬 모델(Qwen3-8B 예정)**만 씁니다. 허용된 로컬 엔드포인트에만 연결하며, 설정되지 않았거나 로컬이 아닌 생성기면 호출하지 않고 답하지 않습니다(`UNAVAILABLE`, fail-closed). 외부 답변 API는 쓰지 않습니다.
     - **Contextual 문맥 생성:** 색인용 문맥 생성이 문서 본문을 처리한다면 로컬 모델만 허용합니다.
     - **금지:** 규제 적합성·증빙 적격성 판단, QA 승인, 제출·공개 가능 여부 판단, Release Gate 우회, 감사관 공개용 사용. 답변·인용은 증빙 선택·Rule Engine·미리 검사·QA·Release Gate의 입력이 아닙니다.
     - **범위 밖 — 별도 실험 과제:** X9 LLM 재정렬은 이번 운영 범위에 넣지 않습니다. 나중에 도입하더라도 문서 내용은 로컬 모델에서만 처리하고, **검색 결과의 순서만** 바꿀 수 있으며 증빙 적격성·QA·Release·공개 승인 판단에는 관여하지 않습니다.
4. Action Item은 **사용자가 확인한 뒤에** 부서 매핑 단계로 넘어갑니다. 부서 매핑은 Python 규칙으로 결정합니다.
5. 증빙 적격성과 오류 검증은 **Python Rule Engine**이 판단합니다.
6. **검색 관련성 ≠ 증빙 적격성 ≠ 공개 승인**입니다. 검색 점수를 적격성, 공개 승인, QA 판단에 쓰지 않습니다.
7. **`AUDIT_READY` ≠ `APPROVED_FOR_RELEASE`**, **QA 공개 승인 ≠ QA Head 감사 종료**입니다.
8. ACL 검사는 **서버에서** 합니다. 화면에서 숨기는 것만으로 권한 검사를 대신하지 않습니다.
9. 외부 공개 경로는 모두 **Release Gate**를 거칩니다. ZIP Export는 다운로드 직전에 Release Gate를 다시 실행하고, 승인되지 않은 문서는 포함하지 않습니다.
10. 주요 업무 이벤트는 **Audit Trail**에 기록하며, Audit Trail은 append-only입니다.

---

## 1. 공통 식별자와 형식

| 항목 | 규칙 | 상태 |
|---|---|---|
| API JSON 필드명 | `snake_case` | PROPOSED |
| enum·코드 값 | `UPPER_SNAKE_CASE` 문자열 | CONFIRMED |
| ID | UUID 문자열 | PROPOSED |
| 시간 | ISO 8601, UTC | PROPOSED |
| 세션 연결 | 세션에 속하는 데이터는 모듈 사이로 주고받을 때 `audit_session_id`를 포함 | PROPOSED |

### DocRef — 문서 버전 식별자

문서 하나의 **특정 버전**을 가리킵니다. 증빙 선택, 공개 승인, Release Gate, ZIP Export, Audit 기록은 모두 이 세 값을 함께 다룹니다.
- **ID·버전·해시 세 값을 모두 쓴다는 원칙은 CONFIRMED**입니다.
- 필드명은 PROPOSED입니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `document_id` | UUID | 문서 버전 식별자 |
| `version` | string | 문서에 표기된 버전 (예: `Rev.3`) |
| `sha256` | string | 파일 바이트의 SHA-256 hex |

- 세 필드는 모두 **필수**입니다(`null` 불가). 해시가 없는 DocRef를 받으면 받는 쪽이 거부합니다 — CONFIRMED (2026-11-05)
- `document_id`는 PDF 파일이 바뀌어도 같을 수 있습니다(seed가 같은 행의 `sha256`만 갱신). 파일을 특정할 때는 `sha256`까지 함께 봅니다.

### ActorContext — 요청 주체

ACL, 승인, Audit 기록에 공통으로 전달하는 요청 주체 정보입니다.

| 필드 | 타입 | 설명 | 상태 |
|---|---|---|---|
| `actor_id` | string | 시연용 사용자 식별자 | PROPOSED |
| `role` | enum | **지금 행동하는 역할 1개** (아래 값) | 필드 PROPOSED / 값 CONFIRMED (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P9) |
| `department_code` | string \| null | 소속 부서 | PROPOSED |

**역할 값** — CONFIRMED (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P9)

| 값 | 역할 | 주로 하는 일 |
|---|---|---|
| `SCRIBE` | Scribe | 감사 요청 등록 |
| `BACK_ROOM_LEAD` | Back Room Lead | 배정 현황 관리 |
| `ASSIGNEE` | 담당자 | 증빙 선택·제출, 담당자 변경 |
| `REVIEWER` | 책임자 | 책임자 review |
| `QA` | QA | 공개 승인·무효화 |
| `SCHEDULER` | 일정 담당자 | 일정 배치 |
| `QA_HEAD` | QA Head | 감사 종료 |
| `ADMIN` | 서버 관리자 | 인원 등록·수정·비활성화, 기본 담당자 표 수정만. 문서 열람·검색·업무 행동 권한 없음 (2026-11-06 합의, [제안 문서](proposal-people-registry.md)) |

- 한 사람은 인원 등록표(§3.1 배정 규칙)에 여러 역할을 가질 수 있고, 요청의 `role`은 그중 **지금 행동하는 1개**입니다. 서버는 모든 API 앞의 공통 확인 함수에서 미등록·비활성이거나 요청의 `role`이 그 사람의 등록 역할에 없으면 403 `ACCESS_DENIED`로 거부합니다 (fail-closed, 신예림, 2026-11-06 합의 [제안 문서](proposal-people-registry.md)).
- **역할 값은 업무 행동 권한에만 씁니다. 문서 검색 권한은 역할 값과 따로 정의**합니다 (§5-A 권한, 최윤지 조건).

**시스템 actor** — PROPOSED (2026-11-09 신예림 제안·최윤지 동의, 유수환 확인 필요)

사람이 아니라 서버 작업이 Audit Trail에 기록할 때 쓰는 ActorContext입니다. 위 역할 값 목록에 넣지 않습니다.

| `actor_id` | `role` | `department_code` | 쓰는 곳 |
|---|---|---|---|
| `system-scheduler` | `SYSTEM` | null | Scheduler(최윤지) — `NOTIFICATION_SENT`·`ESCALATION_TRIGGERED` |

- 시스템 actor는 **API 요청 주체가 될 수 없습니다.** `people` 표에 등록하지 않고, 역할 값에 `SYSTEM`이 없으므로 헤더로 보내면 공통 확인에서 403(`UNKNOWN_ROLE`·`NOT_REGISTERED`)입니다 (테스트로 고정).
- 새 시스템 actor가 필요하면 이 표에 한 줄 추가합니다.

**역할 전환 UI와 actor 전달 방식** — 합의 (2026-11-06 유수환 제안·신예림 확인, 역할 전환 UI #78, 공통 확인 연결 #88)

| 항목 | 내용 |
|---|---|
| 고르는 곳 | 왼쪽 사이드바 맨 위 프로필(사진·이름을 누르면 선택)의 **시연용 역할 전환** 선택기 (유수환, `frontend/src/app/RoleSwitcher.tsx`, 2026-11-14 상단 바에서 이동). "실제 로그인 아님"은 사이드바 아래에 항상 표시 |
| 선택지 | 사람·역할 쌍 7개: `scribe-1`/`SCRIBE`, `val-1`/`ASSIGNEE`, `qa-1`/`REVIEWER`, `head-1`/`QA`, `lead-1`/`BACK_ROOM_LEAD`, `lead-1`/`SCHEDULER`, `head-1`/`QA_HEAD` (2026-11-06 합의한 역할 배정). 인원 등록표(`people`) 시드와 같은 값이어야 함 |
| 서버로 전달 | **모든 API 요청**에 헤더 `X-Actor-Id`(필수), `X-Actor-Role`(필수), `X-Actor-Department`(선택). 화면은 현재 선택값으로 이 헤더를 붙이고, Back Room 패널은 틀의 `context.actor`를 씀 (§5-E) |
| 서버 확인 | 공통 확인 함수(`verify_actor`, 신예림)가 **모든 API에서** 헤더 값을 등록표와 대조 (#88). 실패하면 403 `ACCESS_DENIED` + `details.reason` (위 fail-closed 규칙). 선택지 7개는 모두 시드의 등록 역할이라 통과 |
| 한계 | 로그인이 없어 헤더를 바꾸면 다른 사람이 될 수 있습니다. 역할 확인은 **시뮬레이션 수준**이며 화면·문서에 그렇게 표시합니다 ([api.md §5](api.md#5-요청-주체-mock)) |

---

## 2. API 공통 규칙 — PROPOSED

여러 담당자의 API를 같은 클라이언트에서 다루기 위한 최소 규칙입니다. 그 밖의 URL 이름과 HTTP 메서드 선택은 API 담당자 자율입니다.

- **URL prefix**: `/api/v1`
- **오류 응답**:
```json
{ "error": { "code": "UPPER_SNAKE_CASE", "message": "string", "details": {}, "request_id": "string" } }
```
- **주요 HTTP 상태** — CONFIRMED (2026-11-06 유수환·최윤지·신예림 합의):

| 상태 | 언제 | 코드 |
|---|---|---|
| 403 | 권한 없음. 코드는 하나만 쓰고 사유는 `details.reason`으로 구분합니다 | `ACCESS_DENIED` |
| 404 | 리소스 없음 (없는 경로 포함) | `NOT_FOUND` |
| 409 | 현재 상태에서 할 수 없는 요청 | `INVALID_STATE_TRANSITION` |
| 409 | 다른 사람이 먼저 저장함 (`row_version` 불일치). 화면은 새로 불러온 뒤 다시 시도 | `ROW_VERSION_CONFLICT` |
| 422 | 입력 검증 오류 (모르는 필드, 범위 밖 값, 중복 등) | `VALIDATION_ERROR` |
| 500 | 서버 내부 오류. SQL·스택 등 내부 정보는 응답에 넣지 않고 로그에만 | `INTERNAL_ERROR` |
| 503 | 의존하는 기능을 쓸 수 없음. `<영역>_UNAVAILABLE` + `details.reason` | `SEARCH_UNAVAILABLE`, `FILE_UNAVAILABLE` |

- **403 `details.reason`은 존재 여부·내부 상태를 드러내지 않게** 씁니다. 권한 확인을 대상 조회보다 먼저 하고, 권한 밖 대상과 없는 대상을 같은 응답으로 돌려줍니다. 자세한 원인은 서버 로그·Audit Trail에서 확인합니다 (최윤지 조건). 화면은 사유를 그대로 보여주지 않아도 됩니다.

- **목록 응답**: `{ "items": [], "total": 0, "limit": 50, "offset": 0 }`. 요청은 `?limit=&offset=`
- Rule Engine의 **검증 실패는 API 오류가 아닙니다.** 정상 응답 안에 검증 결과(§5-B)로 담습니다.

---

## 3. 주요 API

다른 담당자가 호출하거나 화면에서 사용하는 API입니다. 경로는 PROPOSED이며, 요청·응답 필드가 계약입니다.

| API (PROPOSED 경로) | 제공 | 주요 사용처 | 권한 검사 책임 |
|---|---|---|---|
| `POST /api/v1/audit-requests`, `GET /api/v1/audit-requests?audit_session_id=` (등록한 요청 목록, 2026-11-10) | 유수환 | Front Room | 유수환 |
| Action Item 조회·수정·확인·담당자 변경 (`/api/v1/action-items/...`) | 유수환 | Command Center, Back Room 패널(최윤지·신예림) | 유수환 |
| `POST /api/v1/search` | 최윤지 | 검색 패널 | 최윤지 (ACL 범위는 신예림 제공, §5-A) |
| 증빙 선택·제출·검증 결과 (`/api/v1/action-items/{id}/evidence...`) | 신예림 | 증빙 패널, Command Center | 신예림 |
| Error Ticket 조회·상태 변경·재검증 (`/api/v1/error-tickets...`) | 신예림 | Error List, Command Center | 신예림 |
| 담당자 문제 보고 (`POST /api/v1/action-items/{id}/error-tickets`) — PROPOSED (2026-11-09 유수환 제안·신예림 구현) | 신예림 | Back Room Error 탭 '문제 보고(사유 필수)' | 신예림 |
| 문서 파일 열람 (`/api/v1/documents/{document_id}/file`) | 신예림 | PDF 열람 UI(최윤지), 증빙 패널 | 신예림 |
| 책임자 검토(`QA_REVIEW` 결정)·공개 승인·승인 무효화 | 신예림 | 책임자 검토 화면 | 신예림 |
| **담당자 PDF 업로드** (`POST /api/v1/action-items/{id}/evidence/upload`, 본문 = PDF 바이트, `X-File-Name` URL 인코딩) — 2026-11-13 유수환 결정 ([ADR-018](architecture-decisions.md#adr-018-qa-검토-단계--담당자-pdf-업로드--부서-혼합-허용)) | 유수환 (상태·이벤트는 신예림 함수 재사용) | Back Room ① 증빙·② Error 탭 | 그 건의 담당자만, `ASSIGNED`·`COLLECTING`만, PDF(`%PDF-`)·20MB까지. 등록 문서 승인 상태 `IN_REVIEW`, 증빙 응답 `uploaded: true`, ZIP manifest `source` = `업로드 문서` (2026-11-14) |
| **QA 검토** (`POST /api/v1/action-items/{id}/qa-check`, `{decision: APPROVE\|REJECT, reason}`) — 2026-11-13 유수환 결정 (ADR-018) | 유수환 (Release Gate·상태 머신 함수 재사용) | Back Room QA Review 탭 | `QA` 역할만, `AUDIT_READY`만. **QA Fail 때 공유 문서** (2026-11-14 신예림·유수환 확인): 공개 승인은 세션 안 DocRef 단위라, 같은 문서를 제출한 **다른 건이 QA 승인 상태**면 그 문서 승인은 무효화하지 않고 `QA_REVIEW_DECIDED.payload.approvals_kept`(`[{document, qa_approved_items}]`, Fail일 때만, 없으면 `[]`)에 남김. Fail(상태·티켓)은 Fail한 건에만. 승인하면 그 건에 QA 승인 기록(`qa_approved_by`·`qa_approved_at`)을 남김(이미 있으면 처음 기록 그대로) |
| **문서 제시** — Front Room에서 감독관에게 PDF를 보여줄 때 (§5-G, `GET /api/v1/document-presentations/{document_id}/file`) | 신예림 | Front Room(유수환) | 신예림 + Release Gate |
| Front Room 결과 기록·조회 (§5-H, `POST /api/v1/action-items/{id}/front-room-results` · `GET /api/v1/front-room-results?audit_session_id=`, 경로 PROPOSED 2026-11-10) | 유수환 | Front Room, Command Center | 유수환 |
| 일정 배치·확정·취소 (`/api/v1/schedule-slots...`, §3.4, PROPOSED) | 유수환 (PROPOSED) | Ready & Schedule 화면, 알림(최윤지) | 유수환 |
| 감사관 명단 조회 (`GET /api/v1/audit-sessions/{id}/auditors`, §3.1, PROPOSED) | 유수환 (PROPOSED) | Front Room, 일정 화면 | 유수환 |
| 인원 관리·기본 담당자 표 (`/api/v1/people...`, `/api/v1/default-assignees...`, PROPOSED 경로) — [제안 문서](proposal-people-registry.md). **MVP 제외, 향후 고도화** ([ADR-011](architecture-decisions.md#adr-011-mvp-개발-범위--인증권한-관리-고도화-제외-핵심-업무-흐름-유지)) — MVP는 시드 스크립트로만 등록 | 유수환 | 관리자 도구 (고도화) | 유수환 (`ADMIN`만) + 공통 확인 함수(신예림) |
| **인원 조회 — 읽기 전용** (`GET /api/v1/people?department_code=&role=&active=`) — PROPOSED (2026-11-09 유수환 제안, ADR-011 보완). 응답 `{person_id, name, department_code, roles, reviewer_id, active}` 목록(§2). 등록·수정은 위 관리자 API(고도화) | 유수환 | 화면의 담당자·책임자 이름 표시, 담당자 변경 창 | 유수환 (공통 확인 함수만, 역할 제한 없음) |
| QA Head 감사 종료 (`POST /api/v1/audit-sessions/{id}/close`, 경로 PROPOSED 2026-11-09, §3.5) | 신예림 | 종료 UI(유수환) | 신예림 |
| ZIP Export 다운로드 (`POST /api/v1/audit-sessions/{id}/export` → `application/zip`, 2026-11-10 유수환·신예림 합의, §7) | 유수환 | ZIP 다운로드 UI | 유수환 (`QA_HEAD`만) + Release Gate(§5-C) |
| Audit Trail 조회 | 신예림 | Command Center 등 | 신예림 |

### 3.1 Action Item 공통 표현

여러 화면과 모듈이 함께 읽는 Action Item의 필드입니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `id` | UUID | |
| `audit_session_id` | UUID | |
| `audit_request_id` | UUID | |
| `display_no` | string (읽기 전용) | 화면 표시 번호. 감사관별 번호 `A-01` 형식 (아래 "감사관 명단과 번호", PROPOSED) |
| `title`, `description` | string | |
| `evidence_type_codes` | string[] | 요구되는 증빙 유형 코드 (코드 목록은 마스터 데이터 `EVIDENCE_TYPES`, [master-data.md](master-data.md)) |
| `status` | enum | §4.1 |
| `status_changed_at` | datetime (읽기 전용) | 지금 상태로 바뀐 시각 (UTC). 상태 머신이 상태를 바꿀 때마다 같은 트랜잭션에서 갱신. 만들 때는 생성 시각. 경과 시간 표시·알림 기준에 씀 — 합의 (2026-11-06 유수환 제안·신예림 동의). 다른 모듈도 상태는 **상태 머신 함수로만** 바꿉니다 |
| `department_codes` | string[] | 부서 매핑 결과. **`ASSIGNED`부터 항상 1개** (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P1). 배열 형식은 유지 |
| `assignee_id` | string \| null | 담당자 (`actor_id`와 같은 형식). **`ASSIGNED`부터 필수** (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P3) |
| `reviewer_id` | string \| null | 책임자. **`ASSIGNED`부터 필수**, `assignee_id`와 같을 수 없음 (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P3) |
| `needs_reassignment` | boolean (읽기 전용) | 담당자나 책임자가 비활성이면 `true`. 저장하지 않고 **조회할 때 계산**합니다. 상태값이 아닙니다 (2026-11-06 합의, [제안 문서](proposal-people-registry.md) §4) |
| `source` | `LLM` \| `MANUAL` | 생성 출처 |
| `product_code`, `lot_code`, `change_number` | string \| null | 검증·검색 범위 (2026-11-05 세 명 합의). Action Item 추출 단계에서 요청문으로 채우고, 확인 화면에서 수정합니다. |
| `request_text` | string \| null | **PROPOSED (STEP 5, 유수환·신예림 합의 전)** — 원래 요청 동사와 공통 식별자를 보존한 독립 요청 문장. 자동 검색(§5-K)의 검색어. 추출 직후 Python 규칙(`app.action_items.request_text`, STEP 9 — C0)으로 채움 — 업무 1건이면 요청 원문 그대로, 여러 건이면 그 업무의 원문 문장 + 그 건 범위 칸 값과, 그 건 description에 있으면서 요청 원문에도 있는 식별자(지시어로 가리킨 대상, STEP 10)만 보충. **v3 (2026-11-14, [ADR-017](architecture-decisions.md) 검토 중)**: 여러 Action Item이 같은 문장을 공유하면(C0가 같은 문장을 주었거나, 같은 문장을 여러 업무가 가리킨다며 비운 경우) 그 묶음만 추출과 같은 LLM으로 항목별 검색어를 나눔(`app.action_items.request_text_v3`) — 원문 구간만 쓰고 원문에 없는 단어·식별자는 넣지 않으며, 결정적 검증(검증 규칙 v1.1)에 실패하면 1회 재생성, 그래도 실패하면 C0로 돌아감(공유 문장이 있던 건은 그 문장, C0가 비웠던 건은 `null`). 부서 분리로 나뉜 같은 업무의 형제 건은 분리 대상에서 빼고 같은 문장을 씀. LLM에는 요청 원문과 그 요청문에서 추출한 항목의 제목·증빙 유형 코드·범위 값만 보냄(문서 본문·제목·검색 결과 없음). 대응 문장을 하나로 정할 수 없으면 `null`(자동 검색 차단, 직원이 입력). 추출 결과의 개수·증빙 유형·범위 칸·부서는 바꾸지 않음. 수동 추가·기존 행은 `null`. DRAFT `PATCH`로 수정(최대 2000자, 공백이면 `null`). **일관성**: 같은 `PATCH`에 `request_text` 없이 `title`·`description`·범위 칸을 바꾸면 저장된 `request_text`를 `null`로 비우고 `ACTION_ITEM_EDITED`에 `request_text_cleared_because`를 남김 (증빙 유형만 바꾸면 유지). DB `action_items.request_text TEXT NULL` (마이그레이션 `61f1299135a9` 초안, 신예림 검토 전) |
| `qa_approved` · `scheduled` | boolean | 읽기 전용, 2026-11-13 (ADR-018). `qa_approved` = `AUDIT_READY` + **그 건에 QA가 직접 승인한 기록**(DB `action_items.qa_approved_by`·`qa_approved_at`, 2026-11-14 유수환 결정 — 다른 건의 QA 승인으로 같은 문서가 공개 승인돼도 이 건은 QA 승인 전) + 제출 증빙이 모두 이 세션에서 공개 승인 `ACTIVE`(QA 승인됨 — 일정 배치·문서 제시 조건). 기록은 `AUDIT_READY`를 떠나면 비워짐(다시 오면 QA가 다시 판단). `scheduled` = `CONFIRMED` 일정이 있음. 화면 단계 이름(QA 검토 → 일정 수립 중 → 감사 대기 중)에만 씁니다 |

**범위 칸의 NULL 의미** — 2026-11-05 세 명 합의
- `DRAFT`(사용자 확인 전)의 NULL은 **미확인**입니다. 이 단계에서는 검색·검증에 쓰지 않습니다.
- `CONFIRMED` 이후의 NULL은 **제한 없음**(범위 검사 안 함)입니다.
- 확인 화면은 빈 칸마다 "제한 없음(범위 검사 안 함)"을 체크해야만 확정할 수 있습니다 (유수환). 서버도 같은 조건을 다시 확인합니다: 확정 요청에 빈 칸 이름을 `unrestricted_scope_fields`로 보내지 않으면 409 `INVALID_STATE_TRANSITION` (신예림, 상태 머신).
  - **변경 제안 — PROPOSED (2026-11-11 유수환, 신예림·최윤지 확인 필요)**: 확인 화면에 범위 칸을 **보이지 않게** 하고(설명의 키워드 강조로만 표시), **요청문에서 자동 추출한 값은 그대로** 검색 필터·Rule Engine 범위로 씁니다(RAG 필터 유지). [확인] 때 **추출 값이 없는 칸만** `unrestricted_scope_fields`로 보냅니다. API·서버 검사는 그대로이고, 바뀌는 것은 "사람이 칸마다 확인·체크" 단계뿐입니다. 한계: 추출이 틀리면 화면에서 고칠 수 없음(추출은 요청문에 적힌 값만 씀), 직접 추가한 Action Item은 범위가 모두 '제한 없음'. 브랜치 `feature/back-room-unified-list`에만 반영, 합의 전 main 병합 금지
  - **삭제 제안 — PROPOSED (2026-11-11 유수환, 신예림 합의 필요)**: 확인 대기(`DRAFT`) Action Item을 잘못 등록했을 때 지울 수 있게 합니다. 물리 삭제가 아니라 `DISCARDED` 상태(사유 포함) + Audit Trail 이벤트로 남기는 안. 필요: 상태 값·마이그레이션·상태 전이·이벤트(신예림), `POST /action-items/{id}/discard`. **지금은 화면 MOCK에서만 동작**(`[MOCK]` 표시, 실제 API 모드에서는 버튼 꺼짐)
- 검색(최윤지)과 Rule Engine(신예림)은 같은 범위 칸을 `action_item_id`로 읽습니다. 문서 쪽 NULL(`공통`·`해당 없음`)은 통과합니다 (값 = X 또는 NULL).

**부서 혼합 허용** — 2026-11-13 유수환 결정 ([ADR-018](architecture-decisions.md#adr-018-qa-검토-단계--담당자-pdf-업로드--부서-혼합-허용)). 이전 "Action Item 1개 = 부서 1개"(2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P1·P2)를 대체
- 확인 화면에서 서로 다른 부서로 가는 증빙 코드를 한 Action Item에 넣어도 저장·확정합니다 (이전 422 `MULTIPLE_DEPARTMENTS` 없음).
- 배정은 **첫 번째 증빙 코드**의 부서·기본 담당자·책임자로 합니다. 걸친 부서는 모두 `DEPARTMENT_ASSIGNED` payload `departments`와 부서 배정 행에 남습니다.
- 추출 모듈은 지금처럼 부서가 다르면 DRAFT 단계에서 나눠 제안합니다 (사용자가 합칠 수 있음).
- 부서 매핑은 **누가 자료를 모으는지**만 정합니다. 문서의 소유 부서와 비교하지 않고, 검색 권한에도 쓰지 않습니다 (§5-A 권한).

**담당자·책임자 배정** — CONFIRMED (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P3·P4·P5, 인원 등록표는 [제안 문서](proposal-people-registry.md)로 변경)
- 인원 등록표는 **DB `people` 테이블**에 두고, `ADMIN`이 관리자 API로 등록·수정·비활성화합니다 (삭제 없음). 필드: `person_id`(= `actor_id`), `name`, `department_code`, `roles`(§1 역할 값, 여러 개 가능), `reviewer_id`(이 사람이 담당자일 때의 책임자, 본인 불가), `backup_id`(선택), `active`, `row_version`. 기본 담당자는 DB `default_assignees`(증빙 코드 → 담당자 1명)이며 역시 `ADMIN`만 고칩니다. 내용은 유수환, 마이그레이션은 신예림. **MVP에서는 관리자 API 없이 시드 스크립트(`python -m scripts.seed_people`)로만 등록합니다. 관리자 API는 향후 고도화** (ADR-011).
- 확정 → 부서 매핑 → 증빙 코드의 기본 담당자와 그 담당자의 등록 책임자를 배정 → `ASSIGNED`. 기본 담당자가 비활성이면 자동으로 다른 사람을 배정하지 않고 409 `DEFAULT_ASSIGNEE_UNAVAILABLE`. 배정할 때 **값을 Action Item에 그대로 저장**하므로, 나중에 등록표가 바뀌어도 이미 배정된 Action Item은 바뀌지 않습니다.
- `ASSIGNED` 전이 시 담당자·책임자 필수와 자기 검토 금지(`assignee_id ≠ reviewer_id`)는 **서버 검사 + DB CHECK 제약**으로 겁니다 (신예림).
- **담당자 변경**: 현재 담당자 본인(`actor_id == assignee_id`)만, `ASSIGNED`·`COLLECTING`에서만 할 수 있습니다. 책임자는 새 담당자의 등록 책임자로 자동으로 바뀝니다. `ASSIGNEE_CHANGED`를 기록합니다 (§6.1). 다른 부서 사람으로 바꾸는 경우는 TBD (§9).
  - **API** — PROPOSED 경로 (2026-11-09 유수환): `POST /api/v1/action-items/{id}/reassign` `{new_assignee_id, reason(필수, 500자 이하), expected_row_version?}` → §3.1 Action Item. 책임자는 요청으로 받지 않고 서버가 정합니다. 상태와 `status_changed_at`은 바꾸지 않습니다. `ASSIGNEE_CHANGED` payload: `before`·`after`(`assignee_id`·`reviewer_id`), `reason`, `trigger`(`SELF` / `INACTIVE_REASSIGN`), `status`.
  - 오류: 역할이 `ASSIGNEE`·`BACK_ROOM_LEAD`가 아님 403 `ROLE_NOT_ALLOWED` · 그 건의 담당자가 아님 403 `NOT_ITEM_ASSIGNEE` · `ASSIGNED`·`COLLECTING` 밖 409 `STATUS_NOT_REASSIGNABLE` · Lead인데 비활성 인원 없음 409 `REASSIGNMENT_NOT_NEEDED` · `row_version` 불일치 409 `ROW_VERSION_CONFLICT` · 422 `VALIDATION_ERROR` + `details.reason`: `REASON_REQUIRED`, `NEW_ASSIGNEE_REQUIRED`, `SAME_ASSIGNEE`, `ASSIGNEE_UNAVAILABLE`(미등록·비활성·ASSIGNEE 없음), `DEPARTMENT_MISMATCH`(같은 부서만, §9 TBD), `REVIEWER_UNAVAILABLE`(새 담당자의 등록 책임자를 쓸 수 없음), `ASSIGNEE_STILL_ACTIVE`(책임자만 비활성일 때 담당자를 바꾸려 함).
- **비활성 인원 재배정** (2026-11-06 합의, [제안 문서](proposal-people-registry.md) §4): 담당자나 책임자가 비활성이면 그 사람은 행동할 수 없고, 이때만 `BACK_ROOM_LEAD`가 재배정합니다(서버가 비활성 여부 확인). 책임자만 비활성이면 담당자는 그대로 두고 책임자를 담당자의 현재 등록 책임자로 다시 지정합니다. 모두 `ASSIGNEE_CHANGED`(사유 포함).
- 다른 사람의 `reviewer_id`·`backup_id`이거나 기본 담당자인 사람은 비활성화할 수 없습니다 (422 `PERSON_IN_USE`, 먼저 바꾼 뒤 비활성화). 관리자 API 수정은 `row_version`이 다르면 409 `ROW_VERSION_CONFLICT`.
- **책임자 직접 제출** — PROPOSED (2026-11-06 신예림 제안·유수환 동의): 증빙 선택·제출은 담당자와 그 건의 책임자 모두 할 수 있습니다. 책임자가 직접 제출하면 다음 책임자 확인을 본인이 하게 되므로(자기 검토), **허용하되** 그 책임자 확인의 결정 기록 payload에 `submitter_is_decider: true`와 제출자 `actor_id`를 남깁니다. 마지막 방어선은 다른 사람이 하는 QA 최종 검토입니다. 화면 배지는 두지 않습니다.
- **배정 구현 (유수환)**: 확정 → `ASSIGNED` 처리에서 `assignee_id`·`reviewer_id`를 반드시 채웁니다 — 구현됨 (#81, [assignment.md](assignment.md)). 신예림이 관련 테스트(`test_state_machine` 등)를 정리하면서 "`ASSIGNED`부터 담당자·책임자 필수" DB CHECK를 추가합니다 ([db-schema.md](db-schema.md)).

**감사관 명단과 번호** — 합의 (2026-11-06 유수환 제안·신예림 동의)

```
감사 세션 ─┬─ 감사관 A (code "A") ─┬─ 감사 요청 ─┬─ Action Item  A-01
           │                       │             └─ Action Item  A-02   ← 분리돼도 각자 번호
           │                       └─ 감사 요청 ─── Action Item  A-03
           └─ 감사관 B (code "B") ─── 감사 요청 ─── Action Item  B-01
```

| 항목 | 규칙 |
|---|---|
| 감사관 명단 | 세션마다 감사관을 등록합니다. 필드: `auditor_id`(UUID, **전체에서 고유** — 다른 테이블이 이 값으로 연결), `audit_session_id`, `code`(대문자 한 글자 `A`~`Z`, **세션 안에서만 고유**), `name`(가상 인물). 같은 감사관이 다른 세션에 오면 MVP에서는 새 행으로 둡니다(세션을 넘는 동일인 연결 없음). MVP는 시드로 넣고(시연: A·B 2명), 등록 API는 세션 시작 방식(§9)이 정해질 때 함께 정합니다 |
| 요청과 연결 | 감사 요청(`AuditRequest`)에 요청한 감사관 `auditor_id`를 **필수**로 둡니다. Front Room에서 접수할 때 고릅니다. 적용 순서: ① DB는 NULL 허용으로 추가하고 **API(유수환)에서 필수 검사** ② 감사관 없이 감사 요청을 만드는 기존 테스트를 정리 ③ 그 뒤 NOT NULL로 변경 (신예림). 진행: ① API 필수 검사·번호 붙이기 구현 (2026-11-09 유수환) ② DB에 직접 만드는 테스트에 테스트 감사관(`support_people.test_auditor`, 코드 `Z`)을 넣어 정리 ③ **NOT NULL 완료** (2026-11-09 신예림, 마이그레이션 `8a3f2c6d1e57`, 감사관 없는 행이 있으면 멈춤) |
| 번호 형식 | `{감사관 code}-{순번}`. 순번은 2자리 0 채움(`A-01`), 100번째부터는 3자리(`A-100`) |
| 누가 붙이나 | **서버**가 Action Item을 만들 때 붙입니다(추출·직접 추가 모두, 유수환 모듈). LLM이나 사용자가 정하지 않고, 화면은 읽기만 합니다 |
| 순번 범위 | (세션, 감사관)마다 1부터. 요청이 아니라 **Action Item 단위**로 셉니다. DRAFT에서 나눈 Action Item도 각자 새 번호를 받습니다 |
| 중복·재사용 | `(audit_session_id, display_no)`는 **세션 안에서 유일** (DB UNIQUE, 신예림). 한 번 쓴 번호는 Action Item이 지워지거나 나뉘어도 **다시 쓰지 않고**, 만든 뒤에는 바뀌지 않습니다 |
| 동시 생성 | 같은 감사관의 Action Item이 동시에 만들어져도 번호가 겹치지 않게, 번호를 매기는 API(유수환)가 **그 감사관 행을 잠그고**(`SELECT ... FOR UPDATE`) 다음 순번을 매깁니다. UNIQUE 제약은 마지막 방어선이며, 그래도 충돌하면 API가 다시 시도합니다 |
| 시연 대본 | [e2e-demo-scenario.md](e2e-demo-scenario.md)의 `AI-01` 표기는 합의 후 이 형식(`A-01`)으로 바꿉니다 |

### 3.2 공개 승인

| 요청 필드 | 응답 필드 |
|---|---|
| `audit_session_id`, `document`(DocRef), `comment` | `id`, `document`(DocRef), `status`(`ACTIVE`/`REVOKED`), `approved_by`, `approved_at` |

- 요청의 `sha256`이 등록된 파일 해시와 다르면 409 `HASH_MISMATCH`를 반환합니다.
- 이 세션의 Action Item에 그 문서의 **열린 BLOCKING Error Ticket**(`OPEN`·`ASSIGNED`·`FIX_IN_PROGRESS`·`RECHECK`)이 있으면 공개 승인을 거부합니다 → 409 `INVALID_STATE_TRANSITION`, `details: {reason: "OPEN_BLOCKING_TICKETS", error_ticket_ids: [...]}`. 화면은 이 목록으로 열린 티켓 바로가기를 보여 줍니다(유수환). 승인할 때만 확인하며, 이미 한 승인과 Release Gate 판정(§5-C)은 바꾸지 않습니다 — CONFIRMED (2026-11-11 조건 A, 최윤지·유수환·신예림)

### 3.3 미정 API — TBD
- Audit Session 시작
- Post-Audit
- 담당자를 다른 부서 사람으로 바꾸는 방식 (같은 부서 안 변경은 §3.1에서 합의)
- (Ready & Schedule은 §3.4로 옮김, 2026-11-06 PROPOSED)

### 3.4 Ready & Schedule — 합의 (2026-11-06 유수환 제안·신예림 동의)

```
AUDIT_READY 목록 ──(일정 담당자 배치)──▶ 일정 칸 CONFIRMED ──▶ SCHEDULE_CONFIRMED ──▶ 알림 T-30 · T-10 (최윤지)
                                            │
                                            └─ 바꾸려면: 취소(사유) ──▶ SCHEDULE_CANCELLED ──▶ 알림 예약 취소 → 새로 배치
```

| 항목 | 내용 |
|---|---|
| 담당 | API·화면 **유수환** (ownership의 "Ready & Schedule 백엔드 담당 TBD"를 이 값으로 제안), 테이블 마이그레이션 신예림, 알림 최윤지 |
| 일정 칸 (`ScheduleSlot`) | `id`, `audit_session_id`, `auditor_id`(§3.1 감사관), `kind`(`ACTION_ITEM` 리뷰 · `FIXED` 감사관 고정 일정(투어·인터뷰) · `BREAK`), `action_item_id`(`ACTION_ITEM`만 필수, 나머지 null), `label`, `starts_at`·`ends_at`(UTC), `status`(`CONFIRMED`/`CANCELLED`), `cancel_reason` |
| 누가 | `SCHEDULER` 역할만 배치·취소. `FIXED`·`BREAK`는 MVP에서 시드로 넣음 |
| 배치 조건 | Action Item이 `AUDIT_READY`일 것 (아니면 409 `INVALID_STATE_TRANSITION`). **QA 승인**(그 건의 QA 승인 기록 + 제출 증빙이 모두 이 세션에서 공개 승인 `ACTIVE`, 2026-11-14 건별 기록 추가)이 있을 것 — 없으면 409 `INVALID_STATE_TRANSITION`, `details.reason = QA_NOT_APPROVED` (2026-11-13, ADR-018). Action Item 하나에 `CONFIRMED` 일정은 **한 번에 1개** |
| 겹침 | 같은 감사관의 `CONFIRMED` 칸끼리 시간이 겹치면 409 `SCHEDULE_CONFLICT` (§4.5). 동시에 두 명이 배치해도 막히도록 **DB에서도 막습니다**: `CONFIRMED` 칸에 한해 같은 `auditor_id`의 시간 범위 겹침 금지 제약 (PostgreSQL 배제 제약, 마이그레이션 신예림). API는 미리 검사해 409를 주고, DB 제약에 걸려도 같은 409로 바꿉니다 |
| 확정 후 변경 | 고치지 않고 **취소(사유 필수) 후 새로 배치**합니다. 기록이 덮어써지지 않게 하려는 것 |
| 다시 열기와의 관계 | 확정 일정이 있는 Action Item은 `AUDIT_READY → COLLECTING`(다시 열기)을 막습니다 (409). 일정 담당자가 먼저 취소합니다. 상태 머신은 일정 테이블을 **읽기만** 하고 쓰지 않습니다 (§8-2, §8 직접 읽기 등록) |
| 기록 | `SCHEDULE_CONFIRMED`·`SCHEDULE_CANCELLED` (§6.1). `entity_type`=`schedule_slot` |
| `SCHEDULE_CONFIRMED` payload | `schedule_slot_id`, `action_item_id`, `display_no`, `auditor_id`, `starts_at`, `ends_at`, `assignee_id`, `reviewer_id` |
| `SCHEDULE_CANCELLED` payload | `schedule_slot_id`, `action_item_id`, `cancel_reason` |
| 알림 (최윤지) | `SCHEDULE_CONFIRMED`의 `starts_at` 기준 30분·10분 전. 받는 사람은 **보낼 때** Action Item의 현재 담당자·책임자로 다시 읽음(그 사이 담당자가 바뀔 수 있음). `SCHEDULE_CANCELLED`면 예약한 알림을 보내지 않음. 비활성 사용자 대체 수신 규칙은 최윤지 자율 |

### 3.5 QA Head 감사 종료 조건 — 합의 (2026-11-06 유수환 제안·신예림 동의), §9 "미완료 요청이 있을 때 종료 허용 여부" 해결

| 항목 | 내용 |
|---|---|
| 누가 | `QA_HEAD`만. API는 신예림 (§3 표), 화면은 유수환 |
| 미완료가 있을 때 | **종료할 수 있습니다.** 실제 감사는 일정에 맞춰 끝나므로 막지 않되, 확인을 거칩니다. 미완료 = `AUDIT_READY`가 아닌 Action Item, 또는 열린 Error Ticket |
| 확인 절차 | 미완료가 있는데 요청에 `acknowledge_incomplete: true`와 `reason`이 없으면 409 `INVALID_STATE_TRANSITION`, `details.incomplete`에 목록(`action_item_id`, `display_no`, `status`)을 담아 돌려줌 → 화면이 목록을 보여 주고 사유를 받아 다시 요청 |
| 기록 | `AUDIT_SESSION_CLOSED` payload에 `incomplete`(위 목록), `open_error_ticket_ids`, `reason`을 남김. 미완료를 안고 종료했다는 사실이 이력에 남습니다 |
| 종료 후 | 새 감사 요청·Action Item 생성·수정·배정, 상태 변경, 증빙 선택·제출, 공개 승인, 일정 변경, Front Room 결과 기록은 409 `INVALID_STATE_TRANSITION`. **조회·Audit Trail 조회·ZIP Export는 가능** (ZIP은 요청마다 Release Gate, §7). **예외: 공개 승인 무효화는 허용** — 종료 뒤 문제가 발견된 문서를 ZIP에서 빼는 것은 안전을 높이는 동작이라서입니다 |
| 차단 구현 | 종료 API와 차단은 신예림(상태 머신·증빙·Release Gate). "세션이 종료됐는지" 확인 함수를 신예림이 하나 제공하고, 유수환 API(Action Item 수정·배정·일정)도 같은 함수를 씁니다 |
| 바뀌지 않는 것 | 종료 ≠ 공개 승인 (§7-8). 종료해도 미승인 문서는 공개되지 않음 |
| 구현 (2026-11-09 신예림) | 요청 `{acknowledge_incomplete: bool, reason: str \| null}` → 200 `{audit_session_id, status: "CLOSED", closed_by, closed_at}`. 미완료 409의 `details`: `{reason: "INCOMPLETE_ITEMS", incomplete[], open_error_ticket_ids[]}`. 종료 뒤 변경 요청 409의 `details`: `{reason: "AUDIT_SESSION_CLOSED"}`. 확인 함수: `app.governance.session_guard.ensure_session_open(session, audit_session_id)` — 종료면 `SessionClosed`(위 409로 매핑). QA_HEAD 아니면 403 `ROLE_NOT_ALLOWED` |

---

## 4. 공통 상태·오류 코드

### 4.1 Action Item 상태 — PROPOSED

여러 담당자가 이 값을 보고 다음 동작을 결정하므로 공통 계약입니다. 상태 전이 규칙과 그 구현은 상태 머신 담당자(신예림) 자율입니다.

| 값 | 의미 | 이 상태로 만드는 모듈 |
|---|---|---|
| `DRAFT` | LLM 추출 직후, 사용자 확인 전 | 유수환 |
| `CONFIRMED` | 사용자 확인 완료 | 유수환 |
| `ASSIGNED` | 부서 매핑과 담당자·책임자 배정 완료 | 유수환 |
| `COLLECTING` | 증빙 수집 중 | 신예림 |
| `SUBMITTED` | 증빙 제출, 검증 대상 | 신예림 |
| `QA_REVIEW` | 검증 통과, QA 검토 중 | 신예림 |
| `AUDIT_READY` | 책임자 검토 통과 | 신예림 |

- 다른 담당자 모듈의 상태를 바꿀 때는 그 모듈이 제공하는 API나 인터페이스를 거칩니다. 상태 값을 직접 쓰지 않습니다.

### 4.2 Rule Engine 오류 코드 — 목록 CONFIRMED / 의미·심각도 PROPOSED

| 코드 | 의미 | 심각도 |
|---|---|---|
| `DOC_MISSING` | Required Evidence Matrix가 요구하는 증빙 유형이 제출되지 않음 | BLOCKING |
| `WRONG_VERSION` | 유효 버전이 아니거나, 해시가 등록된 값과 다름 | BLOCKING |
| `SCOPE_MISMATCH` | 문서의 적용 범위가 Action Item과 맞지 않음 | BLOCKING |
| `UNAPPROVED` | 사내 문서관리 기준에서 승인(발효) 상태가 아님. **외부 공개 승인과는 다름** | BLOCKING |
| `RESTRICTED` | 접근·공개 제한 때문에 증빙으로 제출할 수 없음 | BLOCKING |
| `POTENTIAL_GAP` | 요구 내용과 증빙 사이에 잠재적 공백이 있음. 사람의 판단 필요 | WARNING |
| `OTHER` | 위 코드로 표현되지 않는 문제를 **사람이** 지적함 (책임자·QA 반려 등). **Rule Engine은 이 코드를 내지 않습니다** — PROPOSED (2026-11-06, §4.3) | BLOCKING |

어떤 규칙으로 각 코드를 판정할지는 신예림 자율입니다.

### 4.3 Error Ticket 상태 — 목록 CONFIRMED

`OPEN` · `ASSIGNED` · `FIX_IN_PROGRESS` · `RECHECK` · `RESOLVED` · `REJECTED`

- 기본 흐름은 `OPEN → ASSIGNED → FIX_IN_PROGRESS → RECHECK → RESOLVED`이고, `REJECTED`는 유효하지 않은 티켓을 종결할 때 씁니다.
- **자동 진행 (2026-11-13, 팀 확인):** 사람이 단계를 누르는 횟수를 줄입니다. 상태 값과 기록 이벤트는 그대로이고, 전이도 하나씩 Audit Trail에 남습니다.
  - **규칙 엔진 티켓**: 담당자가 다시 제출하면, 그 건의 열린 규칙 티켓을 서버가 `RECHECK`까지 자동으로 옮긴 뒤 이번 검증 결과로 판정합니다 (사라졌으면 `RESOLVED`, 남았으면 `FIX_IN_PROGRESS`). 부서는 이미 배정된 것, 없으면 제출한 담당자의 부서.
  - **사람이 만든 `OTHER` 티켓(오류 등록·책임자 반려)**: 만들 때 그 건의 배정 부서(없으면 담당자의 부서)로 자동 배정해 `FIX_IN_PROGRESS`로 시작합니다. 담당자는 고친 뒤 '수정 완료'(`RECHECK`)만 누릅니다. 다시 제출로 자동 해결되지 않는 규칙(아래 §4.3)은 그대로입니다.
- 세부 전이 규칙은 신예림 자율입니다.

**사람이 만드는 티켓 `OTHER`** — PROPOSED (2026-11-06 유수환 제안·신예림 동의)

Rule Engine 코드로 표현되지 않는 문제, 특히 검토 단계에서 **사람이 반려**한 이유를 Error Ticket으로 남겨 담당자가 고치고 알림(최윤지)을 받게 합니다. 검토 단계 이름은 검토 흐름 최종안을 따릅니다.

| 항목 | 내용 |
|---|---|
| 언제 만드나 | 검토 단계에서 반려할 때(사유 필수) 그 단계의 상태 전이와 같은 트랜잭션에서 1건 생성. 담당자 단계(`ASSIGNEE`)는 담당자가 '문제 보고'(`POST /api/v1/action-items/{id}/error-tickets`, 사유 필수)로 1건 생성 — PROPOSED (2026-11-09) |
| `error_code` · `severity` | `OTHER` (§4.2) · `BLOCKING` |
| 새 필드 | `created_stage`(`ASSIGNEE`/`REVIEWER`/`QA`, 티켓을 만든 단계, `OTHER`면 필수. 2026-11-09 제외했던 `QA`를 2026-11-13 QA 검토 단계(ADR-018)로 다시 추가 — QA Fail 티켓), `created_by`(`actor_id`, 만든 사람, `OTHER`면 필수), `ticket_reason`(티켓을 만든 사유 — 반려·문제 보고 원문, `OTHER`면 필수. 2026-11-09 최윤지 합의로 `reason`에서 이름 변경), `document`(DocRef \| null, 특정 문서 지적이면) |
| 닫는 규칙 (신예림) | Rule Engine이 판정할 수 없어 **재검증으로 자동 해결되지 않습니다.** 담당자가 고쳐 `RECHECK`로 옮기면, **만든 단계보다 앞 단계에서는 진행을 막지 않고**, 만든 단계에서 승인하면 자동 `RESOLVED`, 다시 반려하면 `FIX_IN_PROGRESS` |
| 기록 | 기존 `ERROR_TICKET_CREATED`·`ERROR_TICKET_STATUS_CHANGED` payload에 `created_stage`·`created_by`·`ticket_reason` 포함. **티켓을 만든 사유는 `ticket_reason`, 상태 변경 사유는 `reason`**으로 나눔 (2026-11-09 최윤지 합의). API 응답(`GET /error-tickets` 항목)과 DB 칸 이름도 `ticket_reason`. 문제 보고 요청 본문은 다른 API처럼 `reason` |
| 알림 (최윤지) | `OTHER` 티켓이 생기면 담당자에게 반려 사유와 함께 알림 |

### 4.4 AUDIT_READY ≠ APPROVED_FOR_RELEASE — 구분 CONFIRMED / 적용 단위 PROPOSED

| | `AUDIT_READY` | `APPROVED_FOR_RELEASE` |
|---|---|---|
| 의미 | Action Item의 감사 대응 준비 완료 | 문서 버전의 외부 공개 승인 |
| 적용 단위 | Action Item | DocRef |
| 외부 공개 허용 | **아니오** | 예 (Release Gate 통과 시) |

### 4.5 모듈 간 오류·사유 코드 — PROPOSED

| 코드 | 쓰는 곳 |
|---|---|
| `ACCESS_DENIED` | 모든 API의 권한 거부 |
| `INVALID_STATE_TRANSITION` | 상태상 허용되지 않는 요청 |
| `SEARCH_UNAVAILABLE` | 검색 서비스 장애 (§5-A). `details.reason`: `SEARCH_NOT_CONFIGURED`, `ACL_NOT_CONFIGURED`, `SEARCH_FAILED` |
| `FILE_UNAVAILABLE` | 문서 파일 저장소를 쓸 수 없음 (파일 열람·문서 제시·ZIP Export). `details.reason`: `FILE_STORE_NOT_CONFIGURED` |
| `ROW_VERSION_CONFLICT` | 동시 수정 충돌 (모든 API 공통, §2) |
| `HASH_MISMATCH` | 해시 불일치 (§3.2, §5-C) |
| `NOT_APPROVED`, `APPROVAL_REVOKED`, `VERSION_MISMATCH`, `ACL_DENIED` | Release Gate 제외 사유 (§5-C) |
| `NOTHING_TO_EXPORT` | 공개 가능한 문서가 없음, 409 (§7-9) — 확정 (2026-11-10 유수환·신예림 합의) |
| `PERSON_IN_USE`, `DEFAULT_ASSIGNEE_UNAVAILABLE` | 인원 관리·배정 (§3.1, [제안 문서](proposal-people-registry.md)) |
| `SCHEDULE_CONFLICT` | 같은 감사관 일정이 겹침, 409 (§3.4) — 합의 (2026-11-06 유수환 제안·신예림 동의) |

---

## 5. 모듈 간 인터페이스

각 인터페이스는 **입력·출력 데이터와 책임**만 정의합니다. 함수인지 HTTP인지, 이름이 무엇인지는 **제공자 자율**입니다.

### A. Action Item → 검색

| 항목 | 내용 |
|---|---|
| 제공자 / 호출자 | 최윤지 (검색) / 검색 패널, Action Item 정보는 유수환 제공 |
| 입력 | `audit_session_id`, `action_item_id` (필수), `query_text` (필수), `evidence_type_codes`, `department_codes`, `top_k`, ActorContext |
| `top_k` | 정수 1–5, 기본 5. Action Item마다 최대 5건 — CONFIRMED (2026-11-05) |
| 범위 | 제품 · Lot · 변경번호는 입력으로 받지 않고 `action_item_id`로 §3.1의 `product_code`, `lot_code`, `change_number`를 읽음. Rule Engine과 같은 값입니다. 범위 값이 NULL(확정 후 "제한 없음")이면 그 항목의 필터를 생략하고, 값이 있으면 `(문서 값 = 범위 값 OR 문서 값 IS NULL)`인 문서만 검색합니다 — CONFIRMED (2026-11-05) |
| 검색 가능 상태 | `ASSIGNED`, `COLLECTING`만 검색합니다. 증빙을 고를 수 있는 상태가 이 둘이기 때문입니다(§5-B, 증빙 선택은 `ASSIGNED`·`COLLECTING`에서만 가능). `DRAFT`(범위 미확인) 검색은 금지 — CONFIRMED (2026-11-05). 그 밖의 상태(`CONFIRMED`·`SUBMITTED`·`QA_REVIEW`·`AUDIT_READY`) → 409 `INVALID_STATE_TRANSITION`. QA 반려·다시 열기로 `COLLECTING`에 돌아오면 다시 검색할 수 있습니다 |
| 출력 | `action_item_id`, `hits[]` — 각 hit: `document`(DocRef, 필수), `title`, `snippet`, `page`, `relevance_score`, `rank` — CONFIRMED (2026-11-05) |
| 금지 | 출력에 적격성, 승인 여부, 추천 판정 같은 필드를 넣지 않음 — CONFIRMED |
| 판단 경계 | 검색은 관련 문서 **후보**만 돌려줍니다. 승인 상태 · 공개 등급 · 문서 유효성(버전·효력 기간) 같은 적격성 판단은 Rule Engine(§5-B)이 하며, 검색은 이 값으로 결과를 걸러내지 않습니다 — CONFIRMED (2026-11-05) |
| 입력 세부 — PROPOSED | `audit_session_id`가 `action_item_id`가 속한 세션과 다르면 422 · `query_text`가 공백뿐이면 422 · `evidence_type_codes`·`department_codes`는 받기만 하고 검색에는 쓰지 않음 (문서별 증빙 유형 조회 기준은 아래 참조. 검색 필터 적용은 별도 미결정) |
| 출력 세부 — PROPOSED | hit 1개 = 문서 버전 1개 (같은 DocRef는 한 번만) · `page`: 1부터 세는 PDF 물리 페이지 · `snippet`: 그 페이지 원문 추출 텍스트의 일부 (생성·요약 문장 아님) · `relevance_score`: 표시용, 같은 응답 안에서만 비교 · `rank`: 1부터 |
| 권한 | **2026-11-12 팀 합의 — 사람별 열람 권한표 삭제: 문서는 사내 모든 직원(등록·활성, `get_actor`)이 검색·열람합니다. ADMIN은 계속 문서 권한 없음(§1).** 허용 범위 함수(`search_allowed_document_ids`, 신예림)와 "범위 밖 문서는 결과에 없음"(최윤지) 인터페이스는 그대로이며, 지금 범위 = 등록된 모든 문서. 외부 공개는 Release Gate가 판정 — ZIP: 공개 등급 + QA 공개 승인(§5-C), Front Room 제시: 감사 대기 + 제출 증빙 + 공개 등급 + QA 공개 승인(§5-G, 2026-11-14 ADR-015 대체). 이전 문구: ~~**최윤지**: ACL이 허용한 범위 밖의 문서는 결과(제목·스니펫 포함)에 나타나지 않아야 함. **신예림**: 그 범위를 계산해 제공. **허용 범위는 담당 부서·부서 매핑이 아니라 사용자 권한과 문서 공개 등급으로 계산**하며, 역할 값(§1)과도 따로 정의합니다. 공개 등급만으로 허용하지 않고 기존 사용자 권한·문서 ACL 계약을 유지합니다 — CONFIRMED (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) §4, 최윤지·신예림). 예: Validation 부서 담당자도 권한이 허용하면 QA 소유 VR-0412를 검색할 수 있음. **허용 범위 형식** — PROPOSED (2026-11-06 최윤지·신예림 합의): `search_allowed_document_ids(session, actor, action_item) -> frozenset[UUID]` (`app.governance.acl`). 등록되지 않은 사용자는 빈 결과가 아니라 `AclDenied`(검색 API 403), 빈 집합은 계산 결과 허용 문서가 없을 때만. 기본 거부: 명시적으로 등록한 사용자에게 명시한 공개 등급만 허용. 사용자별 권한 정책은 TBD — 지금은 테스트 사용자 표로만 검증 ([acl.md](acl.md))~~ |
| 오류 | `action_item_id` 없음 → 404 / 허용 범위가 비어 있음 → 빈 `hits` (오류 아님) / 검색 장애 → 503 `SEARCH_UNAVAILABLE` |
| 기록 — PROPOSED | 검색 1회마다 `SEARCH_EXECUTED` (§6.1). `entity_type`=`action_item`, `entity_id`=`action_item_id`, `payload`=`{query_text, top_k, scope, hits: [DocRef]}` |
| 자율 | 검색 알고리즘, 질의 생성 방식, 점수 산출 방식, ACL 범위 적용 방식, 청크 단위와 저장 구조 (최윤지) |

**문서별 증빙 유형 조회 기준** — 기존 DB·마스터 데이터 정의 반영 (2026-11-05)

- 문서의 증빙 유형은 DocRef의 `document_id`에 해당하는 `documents.id` 행의 **`documents.evidence_type_code`**를 읽습니다. `document_type`은 원문 문서유형이며 증빙 코드와 다릅니다. 조회하는 모듈에서 문서유형·문서번호로 매핑 규칙을 다시 구현하지 않습니다. 시드가 `app.master_data.evidence_code_for()`의 결과를 저장합니다 ([master-data.md §2](master-data.md#2-문서--증빙-코드--evidence_code_fordocument_type-document_number)).
- 스키마는 `VARCHAR(64)`, **NULL 허용**이며 기본값은 없습니다. 이 열에 대한 FK·CHECK·UNIQUE·인덱스는 없고, 증빙 유형을 참조하는 별도 DB 테이블도 없습니다. 정의 근거: [Document 모델](../backend/app/db/models/document.py), [마이그레이션 `d61b69ce8029`](../backend/alembic/versions/20261105_d61b69ce8029_document_evidence_type_code.py).
- 코드 목록은 DB enum이 아니라 [`app.master_data.EVIDENCE_TYPES`](../backend/app/master_data.py)가 관리합니다: `SOP`, `CHANGE_CONTROL`, `VALIDATION`, `STABILITY`, `DEVIATION`, `CAPA`, `MBR`, `QI`, `COA`, `TRAINING`, `CALIBRATION`, `OTHER` ([master-data.md §1](master-data.md#1-증빙-유형-코드-12개)). DB 자체는 이 목록을 강제하지 않습니다.
- NULL을 `OTHER`로 간주하거나 조회 시 재계산하는 규칙은 정해져 있지 않습니다. NULL·목록 밖 값의 검색 필터 처리도 **TBD**이며, 이 갱신으로 필터 적용을 확정하지 않습니다.
- **검증과의 경계:** Rule Engine REQ-01은 Required Evidence Matrix가 준 필수 증빙 코드를 제출 문서의 `documents.evidence_type_code`와 비교합니다 (2026-11-05 전환, 아래 §5-B 필수 증빙 기준, [rule-engine.md](rule-engine.md)). NULL·`OTHER`는 필수를 채운 것으로 보지 않습니다. 검색 필터에서의 NULL 처리는 이와 별개로 TBD입니다. Context Checker는 DocRef와 본문·페이지 원문으로 첨부·원자료 누락을 검사하며, 증빙 유형 매핑을 수행하지 않습니다 ([context-checker.md](context-checker.md)). 이 조회 기준은 §0·§5-B의 적격성 판단이나 공개 승인 조건을 바꾸지 않습니다.

### B. 검색 결과 → Rule Engine

| 항목 | 내용 |
|---|---|
| 제공자 / 호출자 | 신예림 (Rule Engine) / 증빙 제출 시 |
| 연결 원칙 | 검색 결과는 증빙 **후보**일 뿐입니다. 사용자가 증빙 패널에서 선택해 제출한 문서만 검증 대상입니다. — CONFIRMED |
| 입력 | `action_item_id`, `selections[]` (DocRef). 검색 점수는 입력으로 받지 않음 |
| 출력 | `action_item_id`, `passed`, `findings[]`, `rule_set_version`, `validated_at` — 각 finding: `error_code`(§4.2), `severity`, `rule_id`, `document`(DocRef \| null), `message` |
| 조건 | 같은 입력과 같은 `rule_set_version`이면 같은 결과 (재현 가능) — PROPOSED. 문서 정보는 호출자가 보낸 값이 아닌 저장된 값으로 판단 — PROPOSED |
| 권한 | **신예림**: 선택·제출 시 ACL 검사 |
| 필수 증빙 기준 (Required Evidence Matrix) — CONFIRMED (2026-11-05, 유수환·신예림 / 반환 형식 2026-11-11 변경, 유수환·신예림 합의) | **유수환**: `app.master_data.required_codes_for(evidence_type_codes)` → `RequiredEvidence(codes, undetermined)` 또는 `None`. `codes` = 정상 검사할 필수 증빙 코드(정렬, 요청 코드 자신 포함), `undetermined` = 필수를 판단할 수 없는 요청 코드(`OTHER`, 혹시 들어온 목록 밖 코드). 요청 코드가 없으면 `None`. 둘 다 비면 정말 필수가 없다는 뜻. 버전 `MATRIX_VERSION`(표 내용 그대로라 유지). **신예림**: REQ-01이 `codes`를 제출 문서의 `documents.evidence_type_code`와 비교 — 없으면 BLOCKING, NULL·`OTHER` 문서는 필수를 채운 것으로 보지 않음. `undetermined`가 있으면 **그 부분만** REQ-02 `POTENTIAL_GAP`(나머지 코드는 정상 검사 — 예전에는 OTHER가 섞이면 필수 판단 전체를 건너뛰었음), `None`이면 REQ-02, 둘 다 비면 통과. `MATRIX_VERSION`·`required_codes`·`undetermined_codes`를 검증 기록에 남김. 규칙 세트 `2026.11.11-matrix-v1-req2`. 내용: [master-data.md §4](master-data.md#4-required-evidence-matrix--required_codes_forevidence_type_codes) |
| 자율 | 규칙 표현, 실행 순서, Context Checker 구현 (신예림) |

### C. Release Gate → ZIP Export

| 항목 | 내용 |
|---|---|
| 제공자 / 호출자 | 신예림 (Release Gate) / 유수환 (ZIP Export) |
| 입력 | `audit_session_id`, `candidates[]` (DocRef), ActorContext |
| 출력 | `allowed[]` (DocRef), `excluded[]` (DocRef + `reason_code`), `evaluated_at` |
| 제외 사유 | `NOT_APPROVED`, `APPROVAL_REVOKED`, `HASH_MISMATCH`, `VERSION_MISMATCH`, `ACL_DENIED` — PROPOSED |
| 조건 | 다운로드 **요청마다** 다시 호출하며, 이전 판정을 재사용하지 않음 — CONFIRMED. ZIP에는 `allowed`만 포함 — CONFIRMED. 공개 판단 로직을 ZIP Export 쪽에 다시 구현하지 않음 — CONFIRMED |
| 권한 | **신예림**: 문서별 공개 승인과 ACL 판정. **유수환**: 다운로드 요청자의 역할 확인 |
| 자율 | 판정 구현 (신예림), ZIP 생성 구현 (유수환) |
| 구현 (2026-11-10 유수환) | 후보 = 세션의 `ACTIVE` 공개 승인 DocRef 전체. `evaluate_release_gate(..., files_dir=require_files_dir(configured_files_dir()))`로 호출(파일 위치 미설정이면 503, 해시 확인 없이 내보내지 않음). 넣는 바이트는 `file_access.read_verified_bytes`가 해시를 확인한 그 바이트 — 판정 뒤 파일이 바뀌면 ZIP 전체를 멈춤(409 `HASH_MISMATCH`, `details.reason`: `FILE_CHANGED_AFTER_GATE`). 감사 종료 여부는 보지 않음(§3.5) |

### D. 모든 모듈 → Audit Trail

| 항목 | 내용 |
|---|---|
| 제공자 / 호출자 | 신예림 (Audit Trail) / 모든 담당자 |
| 입력 | §6.2의 공통 필드 |
| 조건 | Audit Trail이 제공하는 인터페이스로만 기록하고, 저장소에 직접 쓰지 않음 — CONFIRMED. 기록에 실패하면 해당 업무 변경을 완료로 처리하지 않음 — PROPOSED |
| 자율 | 저장 방식, 무결성 보호 방식 (신예림) |

### E. Back Room 틀과 패널

| 항목 | 내용 |
|---|---|
| 제공자 | 유수환 (Back Room 공통 틀) |
| 사용자 | 최윤지 (검색·열람 패널), 신예림 (증빙·검증·QA 패널) |
| 틀이 패널에 주는 데이터 | `audit_session_id`, 현재 `department_code`, 현재 `action_item_id`, 현재 actor(역할) |
| 검색 → 증빙 패널로 넘기는 후보 | `document`(DocRef), `title`, `relevance_score`(표시용) |
| 조건 | 후보로 넘겨도 **선택된 증빙이 아님**. 증빙 패널에서 선택해야 증빙이 됨 — CONFIRMED. 각 패널은 자기 담당 API를 호출하고, 권한 검사는 그 API 담당자가 함 |
| 전달 방식 | **CONFIRMED (2026-11-06 유수환·최윤지·신예림 합의)**. 틀이 제공하는 React Context(`useBackRoomContext()`, `frontend/src/features/back-room-frame/BackRoomContext.ts`)에 위 값과 함께 `candidates: EvidenceCandidate[]`, `addCandidate(c)`, `removeCandidate(document)`를 둡니다. 아래 "후보 규칙" 참고 |
| 후보 규칙 | ① 검색 패널은 Top 5를 보여 주고, 결과마다 **"후보로 보내기"를 눌렀을 때만** `addCandidate` — 검색 결과 전체를 자동으로 넘기지 않음 ② 같은 DocRef(`document_id`·`version`·`sha256`)는 한 번만 추가 ③ `removeCandidate`는 **아직 증빙으로 등록되지 않은 후보**를 목록에서만 뺌. 등록된 증빙을 빼는 것은 증빙 패널의 제외 API(`EVIDENCE_EXCLUDED`) ④ Action Item을 바꾸면 틀이 후보 목록을 비우고, 증빙 패널도 화면 상태를 초기화 ⑤ `relevance_score`는 표시·정렬 전용 — 증빙 선택 API로 보내지 않음(보내면 422) ⑥ 실제 등록 전까지는 후보 상태로만 유지 (화면 메모리, 새로고침하면 사라짐) |
| 자율 | 컴포넌트 구조, 화면 배치, 각 패널 안의 상태 관리 |

### F. PDF 파서 → 검색 · Context Checker — CONFIRMED (2026-11-05 최윤지·신예림 합의)

파서가 페이지별 원문을 미리 파싱해 저장해 두고, 검색과 Context Checker가 같은 결과를 읽습니다. **파서는 아직 구현되지 않았습니다.** 받는 쪽은 `submit_evidence(..., page_source=get_document_pages)`로 연결합니다 ([context-checker.md](context-checker.md), `ParsedPageLike` Protocol).

| 항목 | 내용 |
|---|---|
| 제공자 / 사용자 | 최윤지 (파서) / 최윤지 (검색), 신예림 (Context Checker) |
| 조회 | `get_document_pages(ref: DocRef) -> list[ParsedPage]`. 미리 파싱·저장해 둔 페이지별 원문을 읽어 반환합니다 (호출할 때 새로 파싱하지 않음) |
| `ParsedPage` | `document`(DocRef), `page`, `text`, `parser_version` |
| `page` | 1부터 시작하는 PDF 물리 페이지, 오름차순 (§5-A `page`와 같음) |
| `text` | PDF에서 추출한 원문 그대로. 표 안의 텍스트도 포함합니다. LLM 요약·가공이나 색인용 문맥은 넣지 않습니다 |
| 오류 | 빈 리스트로 대신하지 않고 명시적 오류를 냅니다: `ref.sha256`이 실제 파일의 SHA-256과 다를 때, 아직 파싱되지 않은 문서일 때. 오류 이름·HTTP 코드는 파서 구현에서 정합니다 (받는 쪽은 종류와 상관없이 판정을 보류) |
| 저장 | DB `document_pages`. `document_sha256`에 파싱한 파일의 해시를 저장합니다. `document_id`는 PDF가 바뀌어도 같을 수 있으므로, 해시가 바뀌면 다시 파싱하고 이전 해시의 결과는 현재 결과로 쓰지 않습니다. 필드는 최윤지가 정의하고 마이그레이션은 신예림이 만듭니다 (§8-5) |
| DB 읽기 · 적재 — PROPOSED (2026-11-09 최윤지·신예림 합의) | **읽기(신예림)** `app.governance.document_pages`: `load_document_pages(session, ref)`(위 `get_document_pages`와 같은 모양) · `db_page_source(session)`(page_source로 넘김). `documents`의 현재 버전·해시와 DocRef를 대조하고 원본 파일은 읽지 않음. 버전·해시 불일치·페이지 없음·중간 페이지 빠짐·파서 버전 섞임은 오류. 권한은 호출자가 확인. 증빙 제출은 이것이 기본 출처. **적재(최윤지)** PDF → `document_pages`, 문서 버전 1건의 페이지 전체를 원자적으로 저장, `documents`의 버전·해시 검증, 실패 시 전체 rollback |

### G. Front Room 문서 제시 → Release Gate — CONFIRMED (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P7)

Front Room에서 담당자·책임자·관련인이 PDF를 띄워 감독관에게 보여주는 것도 **외부 공개**입니다 (§0-9). 감독관이 직접 열지 않습니다.

> **2026-11-14 변경 (ADR-015 대체 — 유수환 결정, ADR 갱신은 유수환) — 제시도 다시 QA 공개 승인을 봅니다.**
> QA 검토 단계(ADR-018)에서 QA 승인 때 제출 증빙의 공개 승인이 함께 만들어지므로, 흐름(QA 승인 → 일정 → Front Room)에 맞춰
> 제시 = Action Item이 `AUDIT_READY` + 그 건의 **제출 증빙** + Release Gate 1~6단계 전부(등록·공개 등급·버전·해시·파일 해시·**QA 공개 승인 `ACTIVE`**). ZIP Export(§7)와 같은 공개 기준입니다.
> 승인이 없으면 403 `ACCESS_DENIED` `details.reason=NOT_APPROVED`, 무효화됐으면 `APPROVAL_REVOKED`. `RELEASE_GATE_EVALUATED.payload.approval_checked`는 예전 기록과 형식을 맞추려고 남기며 이제 항상 `true`입니다.
> ~~2026-11-12 ([ADR-015](architecture-decisions.md#adr-015-front-room-문서-제시는-qa-공개-승인-없이-감사-대기-문서로)): 제시 기준에서 QA 공개 승인을 뺌 (`require_approval=False`, `approval_checked=false`)~~

| 항목 | 내용 |
|---|---|
| 제공자 / 호출자 | 신예림 ('문서 제시' API) / 유수환 (Front Room 화면) |
| 입력 | `audit_session_id`, `action_item_id`, `document`(DocRef), ActorContext |
| 처리 | 한 API 안에서 ① Release Gate 재판정 ② 파일 해시 확인 ③ `DOCUMENT_PRESENTED` 기록. **요청마다** 다시 판정하고 이전 판정을 재사용하지 않음 (§5-C와 같은 원칙). Front Room 화면은 Release Gate를 직접 부르지 않음 — 공개 판단을 한 곳에만 둠 |
| 출력 | 허용되면 문서를 열 수 있는 응답, 아니면 §5-C 제외 사유(`NOT_APPROVED` 등). 세부 형식은 신예림 자율 (PROPOSED) — 구현: 허용이면 PDF 바이트, 막히면 403 `ACCESS_DENIED` + `details.reason`. 추가 확인 — 합의 (2026-11-06, 유수환): Action Item이 `AUDIT_READY`이고 문서가 그 Action Item에 제출된 증빙일 것. `ADMIN`은 403 ([acl.md §6](acl.md#6-공통-요청-주체-확인)) ([release-gate.md §6](release-gate.md#6-front-room-문서-제시-api-contracts-5-g)) |
| 공개 승인 권한 | 공개 승인·무효화는 **`QA` 역할만** 합니다. 책임자가 QA면 책임자 review 화면에서 공개 승인도 함께(API·기록은 따로), 아니면 QA가 공개 승인만 추가로 합니다 |
| 바뀌지 않는 것 | `AUDIT_READY ≠ APPROVED_FOR_RELEASE` (§4.4) — ZIP·문서 제시 모두. (2026-11-12~14에는 제시만 공개 승인 없이 보여 줬음 — ADR-015, 2026-11-14 대체) |

### H. Front Room 결과 표시 — CONFIRMED (2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P8 · 2026-11-14 감사 완료·Fail 구분 추가, 팀 확인)

| 항목 | 내용 |
|---|---|
| 값 | `AUDITED`(감사 완료) · `PASS` · `FAIL` (+ `IN_FRONT_ROOM` 대응 중 — 예전 값, 화면은 더 쓰지 않고 기존 행 호환용으로만 받음). 2026-11-14 `AUDITED` 추가 |
| Fail 구분 (2026-11-14) | `fail_severity`: `MAJOR` · `MINOR` 또는 `null`. **`FAIL`일 때만** 값을 줄 수 있음(다른 결과에 주면 422, DB CHECK도 같음). `FAIL`인데 `null`이면 '검토 중' |
| 흐름 (2026-11-14) | Front Room 감사 대기: QA 서기가 감사 완료 / Pass / Fail 중 하나를 기록 → 기록된 건은 Post-Audit '감사 완료' 탭으로 → 감사 완료는 Pass/Fail을, Fail은 Major/Minor를 고름(새 행으로 쌓임). 감사 종료 탭은 결과 미처리(결과 없음 · 감사 완료만 · 구분 전 Fail)를 보여 줌 — 화면 안내이며 감사 종료 판단 기준(§3.5)은 그대로 |
| 상태 | Action Item 상태(`AUDIT_READY`)는 **그대로** 둡니다. 상태 머신을 바꾸지 않습니다 |
| 저장 | 별도 테이블에 **이력으로 쌓습니다** (덮어쓰지 않음). `AUDIT_READY` 이후에만 기록할 수 있고, 그 전이면 409 `INVALID_STATE_TRANSITION`. 테이블 마이그레이션은 신예림 (§8-1) |
| 기록 | `FRONT_ROOM_RESULT_RECORDED` (§6.1) — payload: 결과, Fail 구분(`fail_severity`, 2026-11-14), 기록자, 메모 |
| 추가 자료 요청 | 결과 값이 아닙니다. Front Room에서 **새 감사 요청 → 새 Action Item**으로 처리합니다 (원 요청과 연결할지는 TBD, §9) |
| 범위 밖 | `FAIL` 이후 Quality Issue 처리 (Major/Minor 구분은 2026-11-14부터 범위 안 — 위 'Fail 구분') |
| 구현 (2026-11-10 유수환, 2026-11-14 갱신) | 요청 `{result, fail_severity?, memo?}`(메모 1000자) → 201 `{id, audit_session_id, action_item_id, result, fail_severity, memo, recorded_by, recorded_at}`. 마이그레이션 `5e2b9d7c1a40`(유수환 작성, 신예림 공유). 기록하는 사람: `SCRIBE`, 또는 그 건의 담당자 본인(`ASSIGNEE`) — 아니면 403 `ROLE_NOT_ALLOWED`/`NOT_ITEM_ASSIGNEE`. `AUDIT_READY`가 아니면 409 (`details.reason`: `NOT_AUDIT_READY`), 감사 종료 뒤 409 (§3.5). 조회는 이력 전체 최근 순, 현재 결과 = 건별 가장 최근 행 |

---

### I. 검색 Top 5 → 증빙 미리 검사 (배지) — CONFIRMED (2026-11-11 최윤지·유수환·신예림: 2026-11-06 방향 합의, 2026-11-09 기록 형식, 2026-11-11 처리 순서 문구·기준일·규칙 버전 칸·배지 문구)

검색 결과 카드에 "이 문서를 내면 규칙에 걸릴지"를 미리 보여주는 배지입니다. **최종 판정이 아니며 아무것도 바꾸지 않습니다.** 최종 판정은 지금처럼 증빙 제출·검증(§5-B)에서만 합니다.

| 항목 | 내용 |
|---|---|
| 제공자 / 호출자 | 신예림 (`POST /api/v1/action-items/{action_item_id}/evidence/precheck`) / 최윤지 (검색 Top 5 카드 배지, #80) |
| 입력 | `documents`: DocRef 1~10건(중복 없음), ActorContext. **검색 점수·순위는 받지 않음** (§0-6) |
| 처리 순서 (앞에서 걸리면 멈춤) | ① 문서가 1~10건이 아니거나 같은 DocRef가 중복 → 422 `VALIDATION_ERROR` ② 요청한 사람이 등록 인원이 아니거나·비활성이거나 `ADMIN`이면 403 `ACCESS_DENIED`(`details.reason`: 공통 확인 사유), 검색 권한이 없으면 403 `OUTSIDE_ACL_SCOPE` — 아무것도 조회하기 전 ③ Action Item이 없으면 404 `NOT_FOUND`, 상태가 `ASSIGNED`·`COLLECTING`이 아니면 409 `INVALID_STATE_TRANSITION` ④ 문서 중 하나라도 그 사람의 검색 허용 범위 밖이거나 없는 문서면 403 `details.reason: OUTSIDE_ACL_SCOPE` (**버전·해시 판정보다 먼저**, 어느 문서인지·존재 여부는 알려주지 않음) ⑤ 통과하면 문서별 규칙(승인·범위·버전·해시·공개 제한·효력일) + 본문 검사(Context Checker) |
| 출력 | 200 `{action_item_id, final: false, rule_set_version, reference_date, context_rule_set_version, context_check_status: RUN \| NOT_CONNECTED, checked_at, results[{document, verdict: BLOCKING \| WARNING \| CLEAR, findings[]}]}`. `verdict`는 BLOCKING finding이 하나라도 있으면 `BLOCKING`, 경고만 있으면 `WARNING`, 없으면 `CLEAR` |
| 심각도 | `verdict`: BLOCKING finding이 하나라도 있으면 `BLOCKING`, WARNING만 있으면 `WARNING`, 없으면 `CLEAR`. `POTENTIAL_GAP`(예: Context Checker `CTX-04` 과거 누락 보완 문장, 본문 미연결)은 **WARNING — 막지 않고 사람 확인 표시만** |
| 판정 기준일 · 규칙 버전 | 기준일은 **감사일**(감사 세션 `audit_date`)이며 응답 `reference_date`(YYYY-MM-DD)로 줌. 규칙 버전은 메타데이터 `rule_set_version`, 본문 `context_rule_set_version`으로 응답과 `EVIDENCE_PRECHECKED`에 함께 남음 (2026-11-11 최윤지 제안·유수환 동의, 기존 칸은 그대로 두고 추가만) |
| 하지 않는 것 | 필수 증빙이 다 모였는지(REQ-01·02)는 묶음 전체를 봐야 해서 보지 않음 · Action Item 상태·`row_version`·증빙 선택·Error Ticket·공개 승인 모두 그대로(`test_nothing_changes_and_only_the_run_is_recorded`로 고정) · 배지 결과를 다음 단계를 여는 근거로 쓰지 않음 |
| 기록 | 호출 1번에 `EVIDENCE_PRECHECKED` 1건 (§6.1). 권한 거부(403)·입력 오류(422)는 기록 없음 |
| 화면 표시 | 검색 순위는 바꾸지 않고 배지만 붙임 (최윤지 화면 자율). 판정 기준일은 **감사일**이라, 과거 시점을 묻는 질문(예: "2025년 7월 당시 유효한 SOP")의 정답 문서도 `WRONG_VERSION`으로 보일 수 있음 — 배지는 `reference_date`로 "감사일 기준" 판정임을 밝힘. 문구 "감사일 기준 최신본 아님"(2026-11-11 확정, 유수환 제안·최윤지 동의) |
| 참고 측정 (2026-11-10, Gold v2 dev 30, 노트북 GPU) | 검색 Top 5의 함정 문서 18건 중 7건에 BLOCKING, 정답이지만 부적격인 문서 2건(DOC-041 원자료 누락, DOC-001 감사일 기준 구버전). Top 10 미리 검사 p50 11.2ms. 상세: 팀 시트 실험 관리 EXP-R1-YR-01 |
| 구현 | `backend/app/governance/precheck.py` (PR #74·#76·#117), 상세 [evidence.md](evidence.md#미리-검사-api) |

### J. 검색 질문 라우팅 + 근거 기반 참고 답변 — PROPOSED

2026-11-11 최윤지 제안, 2026-11-13 신예림·유수환 피드백 반영 — **팀 최종 확인 전**. §0-3 확장(PROPOSED)이 확정돼야 기본값을 켭니다. 기존 §5-A `POST /api/v1/search`는 바꾸지 않습니다.

| 항목 | 내용 |
|---|---|
| 제공자 / 호출자 | 최윤지 (`POST /api/v1/search/answer`) / 최윤지 (Back Room 검색 결과 패널, `VITE_EVIDENCE_ANSWER=true`일 때만) |
| 입력 | §5-A와 같은 요청 본문(`SearchRequestIn`, 알 수 없는 필드 422) · ActorContext |
| 처리 순서 | ① §5-A 검색을 **같은 코드로** 실행: ACL(403) → Action Item(404/422/409) → Scope → B0 Top 5 → `SEARCH_EXECUTED`. 여기서 실패하면 질문은 외부로 나가지 않음 ② 라우터(Jev `jev-1.14.0`, 재시도 없음): 실패·비활성·전송 금지는 `DOCUMENT_SEARCH` ③ `EVIDENCE_ANSWER`면 Top 5 ∩ ACL 허용 ∩ 같은 Scope 안의 **원문 청크**에서 근거 추출 → **로컬 모델**이 답변 생성(허용된 로컬 엔드포인트만. 미설정·로컬이 아닌 생성기는 호출하지 않고 `UNAVAILABLE`) → 서버 검증(인용 원문이 청크·페이지 원문에 그대로 있음, 주장 속 숫자·날짜·코드가 인용 안에 있음, 판단 표현 없음, 부정 극성 일치, 주장과 인용의 글자 겹침 40% 이상). 하나라도 실패하면 답 전체를 버리고 `NO_EVIDENCE`. 마지막 두 항목은 결정적 휴리스틱이며 의미 판정기가 아님 — 반의어 치환(예: 감소→증가)처럼 단어 일부만 바꾼 반대 주장은 통과할 수 있음 |
| 출력 | `action_item_id`, `route`(`DOCUMENT_SEARCH`\|`EVIDENCE_ANSWER`), `route_source`(`jev`\|`fallback`\|`disabled`), `hits[]`(§5-A hit과 같은 필드·같은 순위), `answer_status`(`NOT_REQUESTED`\|`ANSWERED`\|`NO_EVIDENCE`\|`UNAVAILABLE`), `answer_reason`(코드 또는 null), `grounded_answer`(문자열\|null), `claims[{statement, citation_id}]`, `citations[{citation_id, document(DocRef), title, page, section_path, quote}]`, `notice` |
| 금지 | 출력에 적격성·승인·제출 가능·추천 판정 필드 없음(§5-A와 같음). 라우터 confidence는 로그에만. 답변·인용은 증빙 선택·Rule Engine·미리 검사·Release Gate·QA의 입력이 아님 |
| 외부 전송 | 질문만 라우터(Jev)로: `EXTERNAL_LLM_TRANSFER=synthetic_only`일 때만(기본 `deny`). **이 값은 질문 라우터에만 적용**되며 문서 전송을 허용하지 않습니다. Top 5 문서의 제목·본문·청크·근거 발췌·인용 구절은 실제·합성 문서 모두 **외부로 보내지 않음** — 답변은 로컬 모델 전용(§0-3). 외부 답변 API 키 설정은 두지 않음(이전 `EVIDENCE_ANSWER_OPENAI_API_KEY`·`EVIDENCE_ANSWER_MODEL` 제거) |
| 기능 플래그 | 서버 `EVIDENCE_ANSWER_ENABLED=true`(라우팅·답변 경로) + 라우터는 `EXTERNAL_LLM_TRANSFER=synthetic_only`·`TYPESAFE_API_KEY` + 답변은 허용된 로컬 생성기(후속, 미설정이면 `UNAVAILABLE`), 화면 `VITE_EVIDENCE_ANSWER=true`. 모두 기본 비활성이며 §0-3 확장 확정 전에는 켜지 않음 |
| 오류 | §5-A와 같은 코드·HTTP. 라우터·답변 단계 오류는 검색 결과를 막지 않고 `route_source=fallback` 또는 `answer_status=UNAVAILABLE`로 표시 |
| 기록 | 검색은 기존 `SEARCH_EXECUTED`. 답변은 **[§6.1](#61-반드시-기록할-이벤트--대상-confirmed--이벤트-이름-proposed) `EVIDENCE_ANSWER_GENERATED`를 그대로 따릅니다**(별도 payload를 정의하지 않음). 기록 위치: `AnswerService.answer`가 EA 최종 상태를 정한 뒤 요청당 1건, `SEARCH_EXECUTED`와 같은 트랜잭션. `answer_reason`은 정규화된 코드만 |
| 구현 | `ai/rag_service/{router,evidence,answer,external_policy}.py`, `backend/app/search/answer_service.py`, `backend/app/api/search.py`, `frontend/src/features/search/{answerApi.ts,EvidenceAnswerPanel.tsx}` |

### 5-K. Action Item 확정 전 검증 게이트 · 자동 검색 — **PROPOSED (STEP 5 초안, 합의 전)**

> 추출기는 v2 구조(LLM 스키마 칸·`ExtractionResult`·부서 분리) 그대로이고, 프롬프트와 범위 칸 후처리만 `action-item-extraction/v2.1`로 고쳤습니다(STEP 10, 검토 중): 문서 내용을 묻는 사실 확인 질문도 Action Item으로 만들고 증빙 유형을 1개 이상 고르게 함, 같은 대상의 같은 성격 기록 묶음은 1건, 범위 칸 형식(제품 `P-`, Lot `L-`·'Lot' 뒤 번호, 변경 `CHG-`) 안내. Python 후처리는 `app.action_items.identifiers` 형식 규칙(아래 게이트와 같은 기준)으로 문서·자재 번호(`RM-`·`DEV-`·`VR-` 등)를 범위 칸에서 빼고, 다른 칸 형식 값을 맞는 칸으로 옮기고, 업무 문장에 그 칸 형식 식별자가 **하나뿐**일 때만 빈 칸을 채웁니다(보정 내용은 `corrections`에 남김, 요청문에 없는 값은 만들지 않음). 같은 문장(description)·같은 증빙 유형·같은 범위인 LLM 항목은 검색 입력이 같은 한 업무라 한 건으로 합칩니다(STEP 11, `v2.1.1` — 프롬프트 문구는 v2.1과 같음, 유형이 다르면 합치지 않음). **v3 (2026-11-14, [ADR-017](architecture-decisions.md) 검토 중)**: 추출기를 `action-item-extraction/v3`로 바꿨습니다 — 출력 스키마(`LlmExtraction`)·`ExtractionResult`·부서 분리는 그대로이고, 프롬프트(증빙 유형 설명 확장, 답이 담긴 자료 자체의 유형만 고름, 조사 기록+후속 CAPA·같은 시험 결과 묶음은 1건, 서로 다른 이름의 자료는 나눔)와 후처리 Q1(요청 대상 문서번호의 유형이 있으면 다른 부서로 가는 덧붙은 코드 제거, 번호 뒤에 '후속·관련' 등이 오면 상위 사건 식별자로 보고 쓰지 않음, 코드를 더하지 않음)·Q1b(DEVIATION+CAPA인데 일탈·조사 자료 요청이 없으면 DEVIATION 제거)·Q2(같은 문장의 조사 항목+CAPA 항목은 1건, CAPA 효과성 평가를 따로 요청하면 나눠 둠)가 더해졌습니다. 실험용 추출기 선택(환경변수 등)은 두지 않습니다. request_text는 C0 Python 규칙 + 공유 문장만 LLM 분리로 만듭니다(§3.1). 모델은 기존 `LLM_MODEL`로 고르며 기본값은 `gpt-5.4-mini`입니다(STEP 11, [ADR-016](architecture-decisions.md) 검토 중 — `LLM_MODEL=gpt-4o-mini`로 이전 모델 사용 가능). 추출 호출에는 감사관 요청문만 보내고, request_text 분리 호출에는 요청문과 그 요청문에서 추출한 항목의 제목·증빙 유형 코드·범위 값만 보냅니다. 문서 본문·문서 제목·검색 결과는 보내지 않습니다.
> Jev 라우팅·근거 답변은 §5-J(PR #152·#154, 미병합)에 의존하며 `EVIDENCE_ANSWER_ENABLED=true`가 아니면 꺼져 있습니다.

| 항목 | 내용 |
|---|---|
| 확정 전 검증 (`POST /action-items/{id}/confirm`) | 배정(`app.action_items.assignment`, 변경 없음) **전에** `app.action_items.gate.check_confirmable`. BLOCKING이 있으면 422 `VALIDATION_ERROR`, `details.reason = "ACTION_ITEM_GATE"`, `details.findings[{code, severity, field, message}]`, `details.warnings`. 아무것도 저장·배정되지 않음 |
| BLOCKING 코드 | `EVIDENCE_TYPE_REQUIRED`(빈 증빙 유형 — 지금까지 서버는 QA fallback·기본 담당자 `OTHER`로 배정했음), `UNKNOWN_EVIDENCE_CODE`, `SCOPE_FIELD_FORMAT`(다른 칸 형식·문서번호 형식, 예: 제품 칸의 `CHG-2507`), `SCOPE_MULTI_VALUE`(한 칸에 여러 값), `SCOPE_VALUE_BLANK`, `REQUEST_TEXT_SCOPE_MISMATCH`(request_text의 식별자와 범위 칸이 다름) |
| WARNING / INFO | 확정에서는 `REQUEST_TEXT_MULTI_VALUE`(복수 Lot 등)·`REQUEST_TEXT_SCOPE_UNLINKED`가 WARNING. `SCOPE_FORMAT_UNKNOWN`(문서목록에 없는 형식, 값은 유지)·`SCOPE_NOT_IN_REQUEST_TEXT`는 INFO |
| 형식 규칙 | `app.action_items.identifiers` — 문서목록 109건 기준(제품 `P-n`, Lot `L-n`, 변경 `CHG-n`, 문서번호 접두어 16종). 모르는 형식은 틀렸다고 보지 않음 |
| 자동 검색 | `POST /api/v1/action-items/{action_item_id}/auto-search`, 본문 `{audit_session_id}`만 (검색어를 받지 않음, 모르는 칸 422). ⚠️ 처음 제안된 `POST .../evidence`는 신예림의 증빙 선택 API(§3, `governance.py`)와 같은 경로라 쓰지 않음 — 이름은 합의 필요 |
| 순서 | ACL(403) → Action Item 없음(404) → 다른 세션(422) → 상태 ASSIGNED·COLLECTING(409) → `gate.check_searchable`(409 `INVALID_STATE_TRANSITION`, `details.reason = "AUTO_SEARCH_BLOCKED"`, `details.findings`) → 저장된 `request_text`로 §5-A 검색(`SEARCH_EXECUTED`) → §5-J 라우팅·근거 답변 |
| 자동 검색 추가 BLOCKING | `REQUEST_TEXT_MISSING`(`null`·공백 — 기존 행 포함), `REQUEST_TEXT_MULTI_VALUE`, `REQUEST_TEXT_SCOPE_UNLINKED`(request_text에 식별자가 있는데 범위 칸이 비어 '제한 없음'으로 검색되는 경우) |
| 응답 | `action_item_id`, `query_source: "REQUEST_TEXT"`, `request_text`, `scope`, `gate_warnings`, `route`, `route_source`, `hits[{document, title, snippet, page, section_path, relevance_score, rank}]`(§5-A와 같은 Top 5 + `section_path`), `answer_status`, `answer_reason`, `grounded_answer`, `claims`, `citations[{citation_id, document, title, page, section_path, quote}]`, `notice` |
| 문서별 근거 요약 — **PROPOSED (백업 브랜치 `backup/gpt-document-focus` 전용, main 미병합, 합의 전)** | 응답에 `document_focus[{document, status, reason, section_path, page, summary, answer_scope, sources[{section_path, page}]}]` (**v3, 브랜치 `backup/gpt-document-focus-v3`**: 모델은 요구사항별 근거 줄과 문장별 근거 연결만 내고, 서버가 근거 줄 위치로 **출처 목록(복수)**·페이지를 정하며 문장마다 연결된 근거로 검증, FULL/PARTIAL도 서버가 정함. `section_path`·`page`는 첫 출처 — 하위 호환) 추가 (`document-focus-v2.1` — 모델 입력 본문에 파서 소제목 경계 표시 줄(번호 없음, 근거로 고를 수 없음)을 넣음. `answer_scope` = 그 소제목 근거만으로 다 답하면 `FULL`, 일부면 `PARTIAL`(화면에 “요약(일부 답변)”). 같은 소제목 경로가 떨어져 두 번 나오는 문서는 호출 전 `UNAVAILABLE`(`AMBIGUOUS_SECTIONS`)). `EVIDENCE_ANSWER`이고 `EVIDENCE_FOCUS_BACKEND`가 설정됐을 때만 `hits`와 **같은 순서·같은 DocRef**로 문서마다 1개, 그 외에는 `[]`. 모델은 본문 전체에서 근거 줄을 먼저 고르고 그 줄만으로 요약하며, `section_path`는 **서버가 근거 줄의 실제 위치로 정한 소제목 출처**(모델이 고르지 않음, `null` = 문서 머리말), `page`는 근거 첫 줄 페이지(PDF 이동용). 근거 원문·인용은 응답에 없음(서버 내부 검증용). `status` ∈ `ANSWERED`·`NO_EVIDENCE`·`UNVERIFIED`(신규 — 결정적 검증 실패)·`UNAVAILABLE`. 소제목·요약·페이지는 `ANSWERED`일 때만. 기록: `EVIDENCE_ANSWER_GENERATED` payload에 `document_focus[{document, status, reason, section_path, page, summary_sha256}]`·`focus_model`·`focus_backend`·`focus_prompt_version` (요약 원문 없음, 기능이 꺼져 있으면 키 없음). **§0-3은 바꾸지 않았습니다** — 외부(OpenAI) 백엔드는 `EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved` 없이는 호출 전에 `UNAVAILABLE`(`EXTERNAL_DOC_TRANSFER_BLOCKED`)이며, 이 스위치는 §0-3 개정(팀 합의) 전에는 켜지 않습니다. 절차: `docs/runbooks/gpt-document-focus.md` |
| 기록 | 검색은 `SEARCH_EXECUTED`(질의 = request_text). `EVIDENCE_ANSWER` 경로면 `EVIDENCE_ANSWER_GENERATED`(§6.1 payload 그대로) — `DOCUMENT_SEARCH` 경로·거부는 기록 없음 |
| 판단 경계 | 답변·인용은 참고용. 증빙 선택·Rule Engine·미리 검사·Release Gate·QA 판단 입력이 아님 |
| 구현 | `backend/app/action_items/gate.py`·`identifiers.py`(유수환 영역), `backend/app/search/evidence_service.py`·`backend/app/api/action_item_evidence.py`(최윤지) |

## 6. Audit Trail 연동 조건

### 6.1 반드시 기록할 이벤트 — 대상 CONFIRMED / 이벤트 이름 PROPOSED

| 영역 | `event_type` | 기록하는 모듈 |
|---|---|---|
| 감사 요청 | `AUDIT_REQUEST_CREATED` | 유수환 |
| Action Item | `ACTION_ITEMS_EXTRACTED`(모델·프롬프트 버전 포함), `ACTION_ITEM_EDITED`, `ACTION_ITEM_CONFIRMED`(확정한 범위와 '제한 없음' 확정 칸 포함). request_text 관련 payload 키 (§3.1·§5-K PROPOSED, 기존 키는 그대로): `ACTION_ITEMS_EXTRACTED`(`status: OK`일 때)에 `request_text_method`(request_text 생성 규칙 버전 문자열)·`request_text_reasons`(`action_item_ids`와 같은 순서의 생성 사유 코드 배열 — C0: `ORIGINAL_SINGLE`·`ORIGINAL_SPAN`·`FUZZY_SPAN`·`UNRESOLVED`·`SHARED_SENTENCE`·`TOO_LONG`·`EMPTY`, v3 LLM 분리(ADR-017): `GPT_SPLIT`(분리 검색어)·`GPT_SPLIT_SCOPE_PREPENDED`(분리 검색어 앞에 그 건 범위 값을 붙임)·`GPT_FALLBACK_C0`(검증 실패 → 공유 C0 문장)·`GPT_FALLBACK_NONE`(검증 실패 → `null`)), v3에서 더해진 키(2026-11-14, ADR-017 — 기존 키는 그대로): `request_text_model`(분리 호출 모델, 호출 없으면 `null`)·`request_text_prompt_version`(`request-text-split/v1`, 호출 없으면 `null`)·`request_text_gpt_calls`(재생성 포함 호출 수)·`request_text_fallbacks`(C0로 돌아간 묶음 배열 `[{items: [1부터 센 항목 번호], outcome: [사유 코드], causes: [검증 문구]}]`, 없으면 `[]`), `ACTION_ITEM_EDITED`(PATCH가 `request_text`를 비웠을 때만)에 `request_text_cleared_because`(비운 원인이 된 수정 칸 이름 배열). request_text 원문은 `before`·`after`에 들어갑니다 | 유수환 |
| 부서 매핑 | `DEPARTMENT_ASSIGNED`(적용 규칙 포함) | 유수환 |
| 담당자 변경 | `ASSIGNEE_CHANGED`(이전·새 담당자, 이전·새 책임자, 사유) — 2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P5 | 유수환 |
| 검색 | `SEARCH_EXECUTED`(질의, 결과 DocRef) | 최윤지 |
| 근거 기반 참고 답변 | `EVIDENCE_ANSWER_GENERATED` — `EVIDENCE_ANSWER` 경로의 답변 처리가 **끝났다는** 기록, 요청당 1건. **생성 성공을 뜻하지 않으며** 결과는 `answer_status`(`ANSWERED`/`NO_EVIDENCE`/`UNAVAILABLE`)로 구분. 검색 자체는 기존 `SEARCH_EXECUTED`가 그대로 남고, `DOCUMENT_SEARCH` 경로와 권한·상태·입력 거부(403/404/409/422)는 이 이벤트를 남기지 않음. `entity_type`=`action_item`, `entity_id`=`action_item_id`. payload: `action_item_id`, `route`, `route_source`, `router_model`, `router_prompt_version`, `answer_status`, `answer_reason`, `answer_model`, `answer_prompt_version`, `search_config_id`(실행한 B0 검색 설정의 고정 식별자 또는 설정 해시), `evidence_count`(실제 인용된 고유 `(DocRef, page)` 수), `citations[{document: DocRef, page}]`(실제 인용된 것만, ACL·Scope를 통과한 Top 5의 부분집합), `answer_sha256`(사용자에게 반환한 답변 문자열의 UTF-8 SHA-256, `NO_EVIDENCE`·`UNAVAILABLE`이면 null). **질문 원문·문서 발췌·인용 구절·답변 문장은 남기지 않음.** AI 참고 답변 처리 이력일 뿐 **증빙 적격성 판단·공개 승인이 아님**. 이벤트 이름 합의 (2026-11-11 최윤지 제안·신예림 동의). 답변 기능 자체(§0-3 확장, §5-J)는 PROPOSED — 합의 전 기능 플래그 비활성 | 최윤지 |
| 증빙 | `EVIDENCE_SELECTED`, `EVIDENCE_EXCLUDED`, `EVIDENCE_ATTACHED`, `EVIDENCE_SUBMITTED`, `EVIDENCE_UPLOADED`(담당자 PDF 업로드 — payload `action_item_id`, `document`(DocRef), `original_name`, `size`. 2026-11-13 유수환 결정) | 신예림 |
| 검증 | `VALIDATION_RUN`(`rule_set_version`, 결과 요약) | 신예림 |
| 미리 검사 | `EVIDENCE_PRECHECKED` — 미리 검사(§3 `POST .../evidence/precheck`)를 **실행했다는** 기록, 호출 1번에 1건. payload: `action_item_id`, `documents[{document, verdict, error_codes}]`, `rule_set_version`, `reference_date`, `context_rule_set_version`, `context_check_status`, `final: false`. 본문 일부가 들어가는 finding 메시지는 남기지 않음. **최종 판정·책임자 검토·공개 승인이 아니며** 다음 단계를 여는 근거로 쓰지 않음. 권한 거부(403)·입력 오류(422)는 실행이 아니라 기록 없음 — CONFIRMED (2026-11-09 최윤지 동의·신예림 구현, 2026-11-11 기준일·규칙 버전 칸 추가 합의) | 신예림 |
| Error Ticket | `ERROR_TICKET_CREATED`, `ERROR_TICKET_STATUS_CHANGED` | 신예림 |
| QA | `QA_REVIEW_DECIDED`, `RELEASE_APPROVED`, `RELEASE_APPROVAL_REVOKED` | 신예림 |
| Release Gate | `RELEASE_GATE_EVALUATED`(allowed/excluded) | 신예림 |
| ZIP Export | `EXPORT_COMPLETED`(`file_name`, `zip_sha256`, `included`[DocRef], `placements`[`path`, `document_id`, `action_item_id`], `gate_evaluated_at`), `EXPORT_BLOCKED`(`reason`: `NOTHING_TO_EXPORT`/`FILE_CHANGED_AFTER_GATE`). 허용·제외 목록과 사유는 Release Gate의 `RELEASE_GATE_EVALUATED`에 있으므로 다시 남기지 않음. `EXPORT_REQUESTED`는 쓰지 않음 (2026-11-10 유수환·신예림 합의) | 유수환 |
| 파일 열람 | `DOCUMENT_VIEWED`, `ACCESS_DENIED` | 신예림 |
| Front Room 제시 | `DOCUMENT_PRESENTED`(DocRef, Action Item, 보여준 사람) — '문서 제시' API가 기록, 2026-11-06 합의, [제안 문서](proposal-assignment-front-room.md) P7 | 신예림 |
| Front Room 결과 | `FRONT_ROOM_RESULT_RECORDED`(결과, Fail 구분, 기록자, 메모) — 2026-11-06 합의, 2026-11-14 Fail 구분 추가, [제안 문서](proposal-assignment-front-room.md) P8 | 유수환 |
| 인원 관리 | `PERSON_REGISTERED`, `PERSON_UPDATED`, `PERSON_DEACTIVATED`(변경 전·후 값), `DEFAULT_ASSIGNEE_CHANGED`(증빙 코드, 이전·새 담당자) — 2026-11-06 합의, [제안 문서](proposal-people-registry.md). 이름 코드 등록은 신예림. 관리자 API와 함께 **고도화** (ADR-011), MVP에서는 기록되지 않음 | 유수환 (관리자 API) |
| 세션 | `AUDIT_SESSION_STARTED`, `AUDIT_SESSION_CLOSED`(미완료 목록·사유 포함, §3.5) | TBD / 신예림 |
| 스케줄러 | `NOTIFICATION_SENT`, `ESCALATION_TRIGGERED` — 형식은 아래 표 (2026-11-09 신예림 제안·최윤지 동의) | 최윤지 |
| Action Item 상태 | `ACTION_ITEM_STATUS_CHANGED`(before·after·사유) — **모든 상태 변경마다** 상태 머신이 1건. 다른 업무 이벤트(`VALIDATION_RUN` 등)는 그대로 남기고 이 이벤트를 함께 남깁니다. 이벤트가 없던 다시 열기(`AUDIT_READY → COLLECTING`)도 이것으로 기록. `status_changed_at` 갱신과 같은 곳(상태 머신)에서 함께. 합의 (2026-11-06 유수환 제안·신예림 동의) | 신예림 |
| 일정 | `SCHEDULE_CONFIRMED`, `SCHEDULE_CANCELLED` (§3.4) — 합의 (2026-11-06 유수환 제안·신예림 동의) | 유수환 |

**스케줄러 알림 기록 `NOTIFICATION_SENT`** — PROPOSED (2026-11-09 신예림 제안·최윤지 동의·구현)

| 항목 | 내용 |
|---|---|
| actor | 시스템 actor `system-scheduler` / `SYSTEM` (§1) |
| 대상 | `entity_type`=`schedule_slot`, `entity_id`=일정 칸 id, `audit_session_id`=감사 세션 id |
| payload | `schedule_slot_id`, `action_item_id`, `display_no`, `auditor_id`, `reminder`(`T-30`/`T-10`), `offset_minutes`(30/10), `starts_at`, `due_at`(UTC ISO 8601), `assignee_id`, `reviewer_id`, `recipients`(실제 수신자 ID 배열), `skipped_recipients`(`{role, person_id, reason}` 배열, NOT_ASSIGNED/INACTIVE), `channel`(`IN_APP`). 상세: [scheduler-runner.md](scheduler-runner.md) |
| 받는 사람 | 보낼 때 Action Item의 현재 담당자·책임자를 다시 읽습니다. **비활성 사용자는 자동 대체하지 않고 제외하며 `skipped_recipients`에 남깁니다** (이번 범위, 최윤지) |
| 중복 확인 | 같은 (`schedule_slot_id`, `reminder`)의 `NOTIFICATION_SENT`가 있으면 다시 보내지 않습니다. 시간 변경은 '취소 후 새 칸'이라 새 칸 id로 다시 예약되므로 `starts_at`은 키에 넣지 않습니다. `CANCELLED` 칸은 보내지 않습니다 |
| 동시 실행 | Scheduler가 PostgreSQL Advisory Lock으로 한 번에 하나만 실행합니다. Audit Trail에는 알림용 UNIQUE 제약이 없으므로 **exactly-once를 보장하지 않습니다.** IN_APP 전달은 이벤트 INSERT 자체라 기록과 함께 commit/rollback됩니다. 외부 전송은 미구현이며 별도 신뢰성 설계가 필요합니다 |
| `ESCALATION_TRIGGERED` | 같은 actor·대상 형식. payload 세부는 최윤지 자율 |

### 6.2 이벤트 공통 필드 — PROPOSED

| 필드 | 설명 |
|---|---|
| `event_type` | §6.1 |
| `actor` | ActorContext |
| `audit_session_id` | 세션과 무관한 이벤트면 null |
| `entity_type`, `entity_id` | 대상 리소스 |
| `payload` | 변경 전/후 값, DocRef, 사유 등 |
| `occurred_at` | UTC |

### 6.3 append-only — CONFIRMED
기록은 수정하거나 삭제하지 않습니다. 잘못 기록된 경우에도 정정 이벤트를 **추가**합니다.

---

## 7. Release Gate · ZIP Export 연동 조건

| # | 조건 | 상태 |
|---|---|---|
| 1 | 공개 승인은 **DocRef(ID·버전·해시) 단위**로 확인합니다. 하나라도 다르면 승인되지 않은 문서입니다. | CONFIRMED |
| 2 | Release Gate는 문서마다 **ACL**을 검사합니다. | CONFIRMED |
| 3 | ZIP Export는 **다운로드 직전에** Release Gate를 다시 실행합니다. | CONFIRMED |
| 4 | **승인되지 않은 문서는 ZIP에 넣지 않습니다.** 본문, 미리보기, 파일명 모두 포함하지 않습니다. 빠진 문서와 사유는 Audit Trail에 기록합니다. | CONFIRMED |
| 5 | ZIP에 넣는 파일이 승인된 해시와 일치하는지 export 시점에 확인합니다. **Release Gate**가 확인하고(`files_dir`), ZIP은 확인된 바이트(`read_verified_bytes`)만 씁니다. | CONFIRMED (2026-11-10 유수환·신예림 합의) |
| 6 | 공개 승인이 무효화되면, 그 이후의 모든 Export에서 해당 문서가 빠집니다. | CONFIRMED |
| 7 | 무효화 전에 이미 내려받은 ZIP의 처리 | TBD |
| 8 | **QA Head 감사 종료와 공개 승인은 별개입니다.** 종료해도 미승인 문서는 공개되지 않고, 공개 승인을 해도 감사는 종료되지 않습니다. | CONFIRMED |
| 9 | 공개 가능한 문서가 없으면 409 `NOTHING_TO_EXPORT`를 반환합니다 (`EXPORT_BLOCKED` 기록). | CONFIRMED (2026-11-10 유수환·신예림 합의) |
| 10 | ZIP 내부 구성: `README.txt`(`SIMULATION / NOT FOR REGULATORY USE`, 세션, 생성 시각, 생성자) + `manifest.csv`(파일마다 경로·Action Item·문서·버전·해시) + Action Item 폴더 `A-01_<제목>/<파일>` + `기타/`. 폴더 연결은 `evidence_selections`에서 `SUBMITTED`이고 DocRef 세 값이 공개 승인 DocRef와 모두 같으며 **그 Action Item이 `AUDIT_READY`인** 행만(제외·다른 버전 행, 보완·검토 중인 건은 연결 아님 → `기타/`. 2026-11-11 신예림 제안·유수환 결정: 보완 중인 건의 폴더에 함정 문서가 들어가 그 건의 답처럼 보인 문제). 여러 건에 제출된 문서는 각 폴더에 모두 넣고 manifest에도 행을 따로 남김. 어느 건에도 연결되지 않은 승인 문서는 `기타/`에 넣음 — Gate가 허용한 문서를 폴더 문제로 빼지 않음. 번호가 없는 행은 `ITEM-<id 앞 8자리>`. 경로 칸은 `/` `\` `..` 제어문자를 지우고 길이를 자름. Release Gate에서 빠진 문서는 이름도 넣지 않음 | CONFIRMED (2026-11-10 유수환·신예림 합의) |

---

## 8. DB 연동 규칙

DB 설계는 **신예림 자율**입니다. 아래 항목만 다른 모듈과 연결되는 계약입니다.

| # | 규칙 | 상태 |
|---|---|---|
| 1 | 모델과 Alembic 마이그레이션은 신예림만 만듭니다. ([ownership §7](ownership.md#7-db-migration-관리--confirmed)) | CONFIRMED |
| 2 | 다른 담당자 모듈의 데이터는 **쓰지 않습니다.** 쓰기는 그 모듈의 API나 인터페이스를 거칩니다. | CONFIRMED |
| 3 | 다른 모듈의 테이블을 직접 읽는 것은 허용하되, 읽는 테이블과 필드를 아래 표에 등록합니다. 등록된 필드는 바꾸기 전에 사용하는 담당자와 합의합니다. | PROPOSED |
| 4 | Audit Trail과 승인 이력은 물리적으로 삭제하지 않습니다. | CONFIRMED |
| 5 | 검색용 데이터(청크, 임베딩 등)는 최윤지가 필요한 데이터를 정의하고, 신예림이 마이그레이션을 만듭니다. 그 데이터의 내부 형식은 최윤지 자율입니다. | CONFIRMED |

### 다른 모듈이 의존하는 엔티티 — PROPOSED

엔티티 이름과 아래 식별자·필드만 공통 계약입니다. 나머지 컬럼, 관계, 인덱스는 신예림 자율입니다.

| 엔티티 | 다른 모듈이 의존하는 필드 |
|---|---|
| AuditSession | `id`, `status` |
| AuditRequest | `id`, `audit_session_id`, `auditor_id`(NOT NULL, §3.1) |
| Auditor | `auditor_id`(전체 고유), `audit_session_id`, `code`(세션 안 유일), `name` — PROPOSED (§3.1 감사관 명단) |
| ActionItem | §3.1 (PROPOSED 추가: `display_no` — `(audit_session_id, display_no)` UNIQUE, `status_changed_at`) |
| DepartmentAssignment | `action_item_id`, `department_code` (Action Item당 1행, §3.1) |
| Document | DocRef 3필드, `title`, 접근 등급 (값 형식 TBD) |
| EvidenceSelection | `action_item_id`, `document`(DocRef), 선택 상태 |
| ErrorTicket | `id`, `action_item_id`, `error_code`, `status` (PROPOSED 추가: `created_stage`, `created_by`, `ticket_reason` — `OTHER`면 필수, §4.3) |
| ReleaseApproval | `document`(DocRef), `status`(`ACTIVE`/`REVOKED`) |
| Person | `person_id`, `name`, `department_code`, `roles`, `reviewer_id`, `backup_id`, `active`, `row_version` (§3.1) |
| DefaultAssignee | `evidence_type_code`, `person_id` (§3.1) |
| FrontRoomResult | `action_item_id`, `result`(§5-H), `fail_severity`(FAIL일 때만), `recorded_by`, `recorded_at` — 이력 (덮어쓰지 않음) |
| ScheduleSlot | §3.4 필드 전체 (같은 감사관 `CONFIRMED` 시간 겹침 금지 DB 제약) |
| AuditEvent | §6.2 |

| 직접 읽는 모듈 | 테이블·필드 | 등록일 |
|---|---|---|
| 최윤지 (검색 범위 필터) | `action_items`: `id`, `status`, `product_code`, `lot_code`, `change_number` | 2026-11-05 |
| 신예림 (Rule Engine 검증 범위) | `action_items`: `product_code`, `lot_code`, `change_number` / `audit_sessions`: `audit_date` | 2026-11-05 |
| 신예림 (상태 머신 다시 열기 차단, §3.4) | `schedule_slots`: `action_item_id`, `status` | 2026-11-06 |
| 유수환 (ZIP Export, §7-10) | `evidence_selections`: `action_item_id`, `document_id`, `document_version`, `document_sha256`, `status` / `release_approvals`: `audit_session_id`, `document_id`, `document_version`, `document_sha256`, `status` / `documents`: `id`, `doc_key`, `document_number`, `title`, `file_name` / `action_items`: `id`, `audit_session_id`, `display_no`, `title`, `status`(2026-11-11 추가, §7-10) / `audit_sessions`: `id`, `code`, `title`. 조회 전용. 판정은 `evaluate_release_gate`, 파일은 `read_verified_bytes`, 기록은 `record_event` | 2026-11-10 |
| 최윤지 (Scheduler, 구현 현황 / PROPOSED, PR #106) | `schedule_slots`: `id`, `audit_session_id`, `auditor_id`, `kind`, `action_item_id`, `status`, `starts_at` / `action_items`: `id`, `display_no`, `assignee_id`, `reviewer_id` / `people`: `person_id`, `active` / `audit_sessions`: `id`, `status`. 조회 전용이며 슬롯은 발송 전 `FOR SHARE`로 재확인. 세션 종료는 §3.5의 `ensure_session_open` 재사용. Audit Trail 조회·기록은 `list_events`·`record_event` 사용 | 2026-11-09 |

---

## 9. 미결정 사항 — TBD

다른 담당자에게 영향을 주는 미결정 사항만 적었습니다.

| 항목 | 관련 담당 |
|---|---|
| 감사 세션 시작 방식 | 전원 |
| ~~미완료 요청이 있을 때 감사 종료 허용 여부~~ → §3.5 해결안 (PROPOSED, 2026-11-06) | 유수환, 신예림 |
| ~~ZIP 내부 폴더 및 파일 구성~~ → §7-10 확정 (2026-11-10) | 유수환, 신예림 |
| 공개 승인 무효화 전에 이미 내려받은 ZIP의 처리 (§7-7) | 유수환, 신예림 |
| 담당자를 다른 부서 사람으로 바꾸는 방식 (같은 부서 안 변경은 §3.1에서 합의) | 유수환, 신예림 |
| ~~역할 전환 UI와 서버 측 actor 전달 방식~~ → §1 해결 (2026-11-06, UI #78, 공통 확인 #88) | 전원 |
| ~~`QA_REVIEW` 결정자(책임자)와 용어 "QA Review" → "책임자 검토"~~ → 확정 (2026-11-10, [ADR-011](architecture-decisions.md#adr-011-mvp-개발-범위--인증권한-관리-고도화-제외-핵심-업무-흐름-유지)): 결정자는 그 건의 `reviewer_id`(아니면 403 `NOT_ITEM_REVIEWER`), `reviewer_id`가 없으면 임의 배정·검토 완료 처리 안 함 | 전원 |
| 추가 자료 요청으로 만든 Action Item을 원 요청과 연결할지 (§5-H) | 유수환 |
| 책임자 부재 시 `backup_id`로 자동 위임할지 (§3.1) | 유수환 |
| 이 문서의 PROPOSED 필드명·경로 확정 | 각 연결 지점의 제공자·사용자 |
| LangGraph 도입 여부 | 최윤지 (도입 시 다른 모듈과의 연결 지점을 이 문서에 추가) |
| 문서 접근 등급의 값 형식 (합성 데이터의 공개 구분: `내부·감사 공개 가능` / `제한 공개` / `내부 참고 전용`) | 최윤지, 신예림 |
| 합성 데이터와 Gold Set의 저장 경로·형식 (합성 문서 v1은 `backend/dummy_data/`에 있음 — PROPOSED, [ADR-009](architecture-decisions.md#adr-009-합성-문서-더미-v1-109건과-저장-위치)) | 전원 |
| 검색 ACL의 사용자별 권한 정책 (함수 형식은 §5-A에서 합의, 지금은 테스트 사용자 표) | 신예림, 최윤지 |
| `document_pages` 테이블의 세부 컬럼·인덱스 (§5-F, 마이그레이션 전) | 최윤지, 신예림 |
