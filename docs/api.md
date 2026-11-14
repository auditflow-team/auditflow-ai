# Backend API 공통 앱 사용법 (초안)

공용 (처음 추가: 신예림) · 상태: **초안** · 결정 기록: [ADR-010](architecture-decisions.md#adr-010-backend-공통-api-앱-구조와-담당자별-라우터) (검토 중)

## 1. 실행

```bash
cd backend
pip install -r requirements.txt
export DATABASE_URL="postgresql+psycopg://<user>:<password>@localhost:5432/<db>"
uvicorn app.main:app --reload            # http://localhost:8000/docs 에서 API 문서 확인
curl http://localhost:8000/api/v1/health
```

- 검색 라우터가 `ai/` 패키지(numpy·pymupdf·pgvector)를 import하므로 `requirements.txt`에 함께 들어 있습니다. 실제 검색(BGE-M3)까지 쓰려면 `infra/requirements-search.txt`의 torch 등과 모델 캐시가 더 필요하며, 없으면 검색만 503 `SEARCH_NOT_CONFIGURED`입니다 (Docker Compose는 이미지에 포함).

## 2. 라우터 추가하기 (각 담당자)

```python
# backend/app/api/<영역>.py
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.governance.audit_trail import ActorContext

router = APIRouter(route_class=TransactionalRoute, tags=["<영역>"])   # route_class 필수

@router.post("/things")
def create_thing(db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)):
    ...   # 업무 변경 + record_event(...)  → commit은 하지 않음
    return {...}
```

그다음 `backend/app/main.py`의 `ROUTERS`에 `<영역>.router`를 한 줄 추가하고, [ownership.md §4](ownership.md#4-폴더-담당)에 파일을 등록합니다.

- **commit하지 마세요.** `TransactionalRoute`가 처리기가 정상으로 끝나면 응답을 돌려주기 **전에** commit합니다. 예외가 나면 commit하지 않습니다(전부 취소). commit이 실패하면 성공 응답 대신 오류가 나갑니다.
- 왜 `get_db`의 `yield` 뒤에서 commit하지 않는가: FastAPI는 `yield` 뒤 코드를 응답을 만든 뒤에 실행합니다. 그래서 commit이 실패해도 클라이언트가 200을 받습니다(직접 확인함).

## 3. 오류 응답

모든 오류는 contracts §2 형식입니다. 모든 응답 헤더에 `X-Request-ID`가 붙습니다(요청에 있으면 그 값).

```json
{ "error": { "code": "INVALID_STATE_TRANSITION", "message": "...", "details": {}, "request_id": "..." } }
```

| 예외 | HTTP | code | 비고 |
|---|---|---|---|
| `ApiError(status, code, message, details)` | 지정값 | 지정값 | 라우터에서 직접 낼 때 |
| `state_machine.NotFound`, `release_gate.NotFound`, 없는 경로 | 404 | `NOT_FOUND` | contracts §2 |
| `InvalidTransition`(`EvidenceError` 포함), `release_gate.InvalidStateTransition` | 409 | `INVALID_STATE_TRANSITION` | contracts §2 |
| `StaleVersion`, ORM `StaleDataError` (동시 수정 충돌) | 409 | `ROW_VERSION_CONFLICT` | contracts §2 (2026-11-06 합의, 예전 `STALE_VERSION` 대체) |
| `release_gate.HashMismatch` / `VersionMismatch` | 409 | `HASH_MISMATCH` / `VERSION_MISMATCH` | contracts §3.2·§4.5 |
| 입력 검증 실패, `QueryError`, `ReleaseError` | 422 | `VALIDATION_ERROR` | contracts §2 |
| 요청 주체 없음 | 403 | `ACCESS_DENIED` | contracts §2 |
| 그 밖의 예외 | 500 | `INTERNAL_ERROR` | contracts §2. 내부 정보(SQL·스택)는 응답에 넣지 않고 로그에만 |
| 파일 저장소 미설정 | 503 | `FILE_UNAVAILABLE` + `details.reason` | contracts §2·§4.5 |

다른 담당자의 도메인 예외는 `backend/app/api/errors.py`의 `DOMAIN_ERRORS`에 한 줄씩 추가합니다.

## 4. 등록된 라우터

| 라우터 | 담당 | 경로 (모두 `/api/v1` 아래) |
|---|---|---|
| `health` | 공용 | `GET /health` |
| `action_items` | 유수환 | `GET /action-items?audit_session_id=&status=&limit=&offset=`(목록, `needs_reassignment` 포함) · `GET /action-items/{id}` · `PATCH /action-items/{id}`(DRAFT만, 부서 섞임·모르는 코드 422) · `POST /action-items/{id}/confirm`(확정 → 부서·담당자·책임자 배정 → ASSIGNED, 배정 불가 409 `DEFAULT_ASSIGNEE_UNAVAILABLE`) · `POST /action-items`(수동 추가, DRAFT, 그 요청 감사관의 다음 번호) · `POST /action-items/{id}/reassign`(담당자 변경: 담당자 본인, 비활성 인원은 BACK_ROOM_LEAD, `ASSIGNED`·`COLLECTING`만, `ASSIGNEE_CHANGED`) — 응답에 `display_no`·`status_changed_at` — 경로 PROPOSED, [assignment.md](assignment.md) |
| `people` | 유수환 | `GET /people?department_code=&role=&active=&limit=&offset=` (인원 조회, **읽기 전용**, ADR-011 보완 — 경로 PROPOSED) |
| `search` | 최윤지 | `POST /search` (contracts §5-A). 요청 `{audit_session_id, action_item_id, query_text, top_k(1–5, 기본 5), evidence_type_codes?, department_codes?}` (모르는 필드 422, 범위는 요청이 아니라 Action Item에서 읽음) → `{action_item_id, hits[{document{document_id,version,sha256}, title, snippet, page, relevance_score, rank}]}`. 요청 주체 확인(§5) 뒤 검색 ACL: 권한 없음 403 `ACCESS_DENIED` · Action Item 없음 404 · 다른 감사 세션 422 · `ASSIGNED`·`COLLECTING` 외 409 · 허용 문서 0개 200 `hits: []` · 검색 런타임 미설정·인코더-코퍼스 비호환 503 `SEARCH_UNAVAILABLE`(`SEARCH_NOT_CONFIGURED`) · 검색 실패 503(`SEARCH_FAILED`). 런타임 설정: `SEARCH_CORPUS_MODEL_TAG`·`SEARCH_CORPUS_CHUNKER_VERSION`·`DOCUMENT_STORAGE_PATH`, BGE-M3 패키지·모델 캐시 ([infra/README.md](../infra/README.md#검색-런타임-backend-컨테이너)). **`POST /search/answer` — PROPOSED (contracts §5-J, 합의 전·기본 비활성)**: 같은 요청 본문·같은 오류 코드. `/search`와 같은 Top 5에 `route`·`route_source`·`answer_status`·`answer_reason`·`grounded_answer`·`claims[]`·`citations[{citation_id, document, title, page, section_path, quote}]`·`notice` 추가. 설정: `EVIDENCE_ANSWER_ENABLED`·`EXTERNAL_LLM_TRANSFER`(질문 라우터 전용)·`TYPESAFE_API_KEY`. 답변은 로컬 모델 전용 — 외부 답변 API 키 없음, 로컬 생성기 미설정이면 `UNAVAILABLE` (contracts §0-3) |
| `audit_requests` | 유수환 | `GET /audit-requests?audit_session_id=`(등록한 요청 목록, 받은 순, 요청별 감사관 code·Action Item 수 — Front Room 대화에 등록 요청을 다시 보여 줌. 대화 메시지 저장 API는 없음) · `POST /audit-requests`(요청 원문 + **요청한 감사관 `auditor_id` 필수** — 없거나 다른 세션의 감사관이면 422 `UNKNOWN_AUDITOR` → LLM 추출 → DRAFT Action Item마다 감사관 번호 `A-01`, `ACTION_ITEMS_EXTRACTED`에 모델·프롬프트 버전). 추출 실패·LLM 미설정이어도 원문은 저장하고 `extraction.status = FAILED`로 응답 (수동 추가로 이어감). `extraction.message`에 원인(키 없음·401 키 오류·429 크레딧·모델 권한·연결 실패, 키 값·OpenAI 응답 원문 제외)을 담아 Front Room에 보여 줌 · `GET /audit-sessions/{id}/auditors`(감사관 명단, code 순, MVP는 시드 A·B) — 경로 PROPOSED |
| `schedule` | 유수환 | `GET /schedule-slots?audit_session_id=&status=`(시작 시각 순, 고정 일정·휴식 포함) · `POST /schedule-slots`(`SCHEDULER`만, `AUDIT_READY` Action Item을 감사관 일정에 배치 = 확정, `SCHEDULE_CONFIRMED`) · `POST /schedule-slots/{id}/cancel`(`SCHEDULER`만, 사유 필수, `SCHEDULE_CANCELLED`). 같은 감사관 확정 칸과 겹치면 409 `SCHEDULE_CONFLICT`(DB 배제 제약 위반도 같은 409, `details.conflicting_slot`), 건당 확정 1개는 409 `INVALID_STATE_TRANSITION`(`ALREADY_SCHEDULED`), `AUDIT_READY`가 아니면 409(`NOT_AUDIT_READY`), QA 승인 전이면 409(`QA_NOT_APPROVED`, 2026-11-13). 시각은 시간대 있는 ISO 8601만, 응답은 UTC — contracts §3.4, 경로 PROPOSED |
| `front_room` | 유수환 | `POST /action-items/{id}/front-room-results`(`{result: AUDITED\|PASS\|FAIL (+예전 IN_FRONT_ROOM), fail_severity?: MAJOR\|MINOR (FAIL만, 아니면 422), memo?}` → 201, `SCRIBE` 또는 그 건의 담당자, `AUDIT_READY`만 — 아니면 409 `NOT_AUDIT_READY`, `FRONT_ROOM_RESULT_RECORDED`) · `GET /front-room-results?audit_session_id=`(이력 전체 최근 순). 결과는 Action Item 상태가 아님 — contracts §5-H, 경로 PROPOSED |
| `export` | 유수환 | `POST /audit-sessions/{id}/export` → `application/zip` (`QA_HEAD`만, `Content-Disposition: attachment`). 요청마다 Release Gate 재판정(파일 해시 포함) 후 통과 문서만 넣음. 0건이면 409 `NOTHING_TO_EXPORT`(`EXPORT_BLOCKED` 기록·commit), 판정 뒤 파일이 바뀌면 409 `HASH_MISMATCH`(`details.reason`: `FILE_CHANGED_AFTER_GATE`), 파일 위치 미설정 503 `FILE_UNAVAILABLE`. 성공 시 `EXPORT_COMPLETED`. 감사 종료 뒤에도 됨 — contracts §5-C·§7 |
| `governance` | 신예림 | 증빙: `GET·POST /action-items/{id}/evidence`, `POST .../evidence/{document_id}/exclude`, `POST .../evidence/submit`, `POST .../evidence/precheck`(미리 검사, PROPOSED, [evidence.md](evidence.md#미리-검사-api)) · Error Ticket: `GET /error-tickets`, `POST /error-tickets/{id}/status`, `POST /action-items/{id}/error-tickets`(담당자 문제 보고 → OTHER, PROPOSED, [state-machine.md §2-1](state-machine.md#2-1-사람이-만드는-other-티켓-contracts-43-90)) · QA: `GET /audit-sessions/{id}/qa-review`(`include_ready=true`면 감사 대기 건도, 2026-11-13, [evidence.md §3](evidence.md#3-화면-back-room-증빙--검증-패널)), `POST /action-items/{id}/qa-decision` · 공개 승인: `POST /release-approvals`, `POST /release-approvals/{id}/revoke` · 감사 종료: `POST /audit-sessions/{id}/close`(QA_HEAD, contracts §3.5) · Audit Trail: `GET /audit-events` (읽기 전용) · 파일 열람: `GET /documents/{document_id}/file` ([acl.md §5](acl.md#5-문서-파일-내부-열람-api)) · Front Room 문서 제시: `GET /document-presentations/{document_id}/file` ([release-gate.md §6](release-gate.md#6-front-room-문서-제시-api-contracts-5-g)) · **2026-11-13 (ADR-018)**: `POST .../evidence/upload`(담당자 PDF 업로드, 증빙 응답에 `uploaded`, 문서 승인 상태 `IN_REVIEW`, 본문 PDF 바이트·`X-File-Name` URL 인코딩, 201 증빙 선택 응답, PDF 아님·상태 409, 다른 사람 403, 20MB 초과 413, 저장 위치 미설정 503 `FILE_UNAVAILABLE`) · `POST /action-items/{id}/qa-check`(`{decision, reason}`, QA만, `AUDIT_READY`만 → `{action_item_id, status, row_version, qa_approved}`; Fail은 사유 필수·`COLLECTING`·QA 단계 티켓) |

- 증빙 제출의 본문 검사는 기본으로 DB `document_pages`를 읽습니다 (`app.governance.document_pages`, 2026-11-09 전환). [임시] `PARSED_PAGES_DIR`가 있으면 그 폴더의 파싱 결과(JSON)를 대신 읽습니다 (`app/api/page_source.py`, 공용). 페이지가 저장되지 않은 문서는 본문 검사가 POTENTIAL_GAP 경고로 남깁니다.
- 입력 모델은 모르는 필드를 거부합니다(422). 예: 검색 점수, 필수 증빙 기준을 요청으로 보내 판정을 바꿀 수 없습니다.
- 직접 만든 검증(`field_validator`, 예: 공백만 있는 사유)이 실패해도 422입니다. 오류 상세(`details.errors`)의 예외 객체는 문자열로 바꿔 응답합니다(예전에는 JSON 변환 실패로 500).
- 검증 실패는 API 오류가 아니라 200 응답 안의 결과입니다 (contracts §2).

## 5. 요청 주체 (헤더는 MOCK, 확인은 실제)

`get_actor`는 헤더에서 읽습니다: `X-Actor-Id`(필수), `X-Actor-Role`(필수). 로그인 없는 시뮬레이션이라 화면의 시연용 역할 전환(유수환)이 값을 넣습니다 (헤더 전달 자체가 MOCK).

받은 값은 **인원 등록표(`people`)로 확인합니다** (2026-11-06 합의, [acl.md §6](acl.md#6-공통-요청-주체-확인)).
- 미등록·비활성·계약에 없는 역할·그 사람에게 등록되지 않은 역할 → 403 `ACCESS_DENIED` + `details.reason`(`NO_ACTOR`·`NOT_REGISTERED`·`INACTIVE`·`UNKNOWN_ROLE`·`ROLE_NOT_REGISTERED`). 거부는 `ACCESS_DENIED`(entity_type `api_request`, entity_id = 라우트 이름, payload에 method·path·reason)로 기록하고 저장한 뒤 응답합니다.
- `X-Actor-Department`는 무시하고 등록표의 부서를 씁니다.
- **조회 API도 같습니다** (2026-11-09): 신예림 담당 조회 `GET /action-items/{id}/evidence`, `GET /error-tickets`, `GET /audit-sessions/{id}/qa-review`, `GET /audit-events`도 요청 주체 확인을 거칩니다 (#88 때 바꾸는 API에만 붙어 빠져 있었음). 헤더 없이 부르면 403.
- 테스트: `tests/backend/conftest.py`의 `api_people` fixture가 시연 인원 시드 + 테스트 전용 3명(`demo-user`, `demo-limited`, `admin-1`)을 넣습니다. DB 없이 라우터만 시험할 때는 `app.dependency_overrides[get_actor]`로 바꿔 끼웁니다.
