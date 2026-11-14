# DB 스키마 (초안)

담당: 신예림 · 상태: **초안** · 기준 마이그레이션: `backend/alembic/versions/` (초기 `26b6dfa3db3a` → 범위 칸 `d78f243e13c1` → 검색 테이블 `97a03e298c19` → 증빙 유형 코드 `d61b69ce8029` → … → 감사관·화면 번호 `b72d51ea415c` → 일정 칸 `0dfd5f8b58fd` → OTHER 티켓 `3e8a1f6c2b90` → `ticket_reason` 이름 변경 `5c1d9e7a2f34` → 감사 요청 감사관 필수 `8a3f2c6d1e57`)

DB 내부 설계는 담당자 자율입니다 ([ownership.md §5](ownership.md#5-담당자-자율-영역)).
다른 모듈과 연결되는 엔티티·필드는 [contracts.md §8](contracts.md#8-db-연동-규칙)을 따르며, 이 문서는 그 구현을 설명합니다.
표기: **CONFIRMED** 팀 확정 · **PROPOSED** 제안(합의 전) · **TBD** 미결정

## 1. 테이블

| 테이블 | contracts §8 엔티티 | 설명 |
|---|---|---|
| `audit_sessions` | AuditSession | 감사 1회. `status`: `ACTIVE`·`CLOSED` (PROPOSED, 시작 방식 TBD) |
| `audit_requests` | AuditRequest | Front Room 요청 원문. `auditor_id` → `auditors` (요청한 감사관, contracts §3.1·#90). **NOT NULL** (추가 `b72d51ea415c` → NOT NULL `8a3f2c6d1e57`, 감사관 없는 행이 있으면 마이그레이션이 멈추고 추측해 채우지 않음). 테스트에서 DB에 직접 만들 때는 `support_people.test_auditor(session, audit_session_id)` |
| `auditors` | Auditor (#90) | 감사 세션별 감사관 명단. `code`는 대문자 한 글자(`A`~`Z`, CHECK·길이 1), 세션 안에서 UNIQUE(`uq_auditors_session_code`). `last_seq`는 화면 번호 다음 순번(0 이상) |
| `action_items` | ActionItem | contracts §3.1 필드 + `row_version`(낙관적 잠금). 담당자 `assignee_id`·책임자 `reviewer_id` → `people`. `status_changed_at`(지금 상태로 바뀐 시각, 상태 머신만 갱신. 마이그레이션 `7c2d5e1f3a40`, 기존 행은 `updated_at`으로 채운 근사값). `display_no`(화면 번호 `A-01`, 형식 CHECK `^[A-Z]-[0-9]{2,}$`, 세션 안 UNIQUE, NULL 허용) — 아래 화면 번호 참고. `request_text TEXT NULL`(자동 검색 입력 문장 — contracts §3.1·§5-K PROPOSED. 마이그레이션 `61f1299135a9`. v2 추출 직후 Python 규칙이 채우고, 못 정하면·기존 행·직접 추가는 NULL. NULL이면 자동 검색이 409 `REQUEST_TEXT_MISSING`). `qa_approved_by VARCHAR(64) NULL`·`qa_approved_at TIMESTAMPTZ NULL`(건별 QA 승인 기록 — QA 검토 단계 ADR-018 후속, 2026-11-14 유수환 결정. 마이그레이션 `9d4f7b2e6c18`. `qa_check.decide_qa` 승인만 채우고 `AUDIT_READY`를 떠나면 상태 머신이 비움. CHECK: 둘은 함께 · 값은 `AUDIT_READY`일 때만. 기존 행은 지금 `AUDIT_READY`가 된 뒤의 마지막 QA 단계 결정이 승인인 건만 Audit Trail 기록으로 채움) |
| `department_assignments` | DepartmentAssignment | Action Item × 부서. 적용 규칙 `rule_id` 기록 |
| `documents` | Document | 문서 **버전** 1건 = 1행. `id`가 DocRef의 `document_id`. `evidence_type_code`(NULL 허용)는 마스터 데이터의 증빙 유형 코드 |
| `evidence_selections` | EvidenceSelection | 선택 당시 `document_version`·`document_sha256`을 복사해 보관. `status`: `SELECTED`·`EXCLUDED`·`SUBMITTED` (PROPOSED) |
| `error_tickets` | ErrorTicket | 오류 코드·심각도·상태는 contracts §4.2·§4.3 값만 허용. 사람이 만드는 `OTHER` 티켓용 `created_stage`(`ASSIGNEE`·`REVIEWER`)·`created_by`·`ticket_reason` — 아래 OTHER 티켓 참고 |
| `schedule_slots` | ScheduleSlot (contracts §3.4, #90) | 감사관별 일정 칸. `kind`: `ACTION_ITEM`(리뷰 칸, `action_item_id` 필수)·`FIXED`·`BREAK`(Action Item 없음). `status`: `CONFIRMED`·`CANCELLED`(취소 사유 필수). 아래 일정 칸 참고 |
| `release_approvals` | ReleaseApproval | DocRef 단위 공개 승인. `ACTIVE`·`REVOKED` |
| `audit_events` | AuditEvent | contracts §6.2 공통 필드. append-only |
| `people` | Person | 인원 등록표. PK `person_id`(= `actor_id`). `roles`는 contracts §1 역할 값 배열(최소 1개, CHECK). `reviewer_id`·`backup_id` → `people`, 책임자 본인 불가(CHECK). 삭제 없이 `active`로 비활성화. `row_version` 낙관적 잠금 |
| `default_assignees` | DefaultAssignee | 증빙 코드(PK) → 기본 담당자 1명(`people`) |
| `front_room_results` | (contracts §5-H) | Front Room 결과 이력. `result`: `IN_FRONT_ROOM`·`AUDITED`·`PASS`·`FAIL`(CHECK), `fail_severity`: `MAJOR`·`MINOR`·NULL(CHECK, `FAIL`일 때만 — 2026-11-14 마이그레이션 `5e2b9d7c1a40`). Action Item·감사 세션 FK, `memo`, `recorded_by`(actor_id), `recorded_at`. **append-only** — 현재 결과는 그 Action Item의 최근 행. 기록 API는 유수환 |
| `document_pages` | (검색용, contracts §8-5) | 페이지별 원문 추출 텍스트. PK `(document_id, document_sha256, page)`. Context Checker가 읽음. 필드 정의: 최윤지 |
| `document_chunks` | (검색용, contracts §8-5) | 검색 청크와 임베딩 `VECTOR(1024)`. UNIQUE `(document_id, document_sha256, chunk_index)`. 필드 정의: 최윤지 |

**검색용 테이블 주의점** (마이그레이션 `97a03e298c19`)
- 두 테이블 모두 **실제로 파싱한 PDF의 SHA-256**을 함께 저장합니다. 파일이 바뀌어 `documents.sha256`이 달라지면, 예전 해시의 행은 현재 문서 버전의 텍스트가 아닙니다. 조회할 때 `documents.sha256 = document_sha256` 조건을 걸어야 합니다.
- 범위(제품·Lot·변경)는 `documents`에서 조인해 쓰고, 이 테이블에는 저장하지 않습니다.
- **임베딩 차원 1024**는 BAAI/bge-m3 dense 출력 차원입니다. 최윤지가 공식 모델 카드로 확인했습니다(2026-11-05). 실제 모델을 실행할 때의 차원 검증은 검색 코드에서 추가할 예정입니다. 바꾸려면 새 마이그레이션이 필요합니다.
- alembic은 `vector` 타입을 알아보지 못합니다. 그래서 `alembic check`(테스트 `test_models_match_migration`)는 차원이 달라져도 감지하지 못하고 경고(`Did not recognize type 'vector'`)만 냅니다. 이 부분은 `tests/backend/db/test_search_tables.py`가 실제 컬럼 타입을 직접 확인합니다.
- 벡터 검색 인덱스(HNSW 등)는 아직 만들지 않았습니다. 시연 데이터 규모에서는 전체 비교로 충분하다고 봅니다. 필요하면 최윤지 요청으로 추가합니다.

**화면 번호 `display_no`** (마이그레이션 `b72d51ea415c`, contracts §3.1)
- `app.db.display_no.next_display_no(session, auditor_id)`가 감사관 행을 `SELECT ... FOR UPDATE`로 잠그고 `last_seq`를 1 올려 `A-01`처럼 돌려줍니다. 동시에 번호를 받아도 겹치지 않고, 두 번째 요청은 첫 트랜잭션이 끝날 때까지 기다립니다.
- 지운 Action Item의 번호는 다시 쓰지 않습니다. 100번째부터는 `A-100`입니다.
- Action Item을 만들 때 이 함수로 번호를 받는 것은 Action Item 생성 담당(유수환)이 연결합니다.

**일정 칸 `schedule_slots`** (마이그레이션 `0dfd5f8b58fd`, contracts §3.4)
- **같은 감사관의 확정 칸끼리 시간이 겹치면 DB가 거부합니다**: 배제 제약 `ex_schedule_slots_auditor_no_overlap` — `EXCLUDE USING gist (auditor_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&) WHERE status = 'CONFIRMED'`. 끝난 시각에 바로 시작하는 칸은 겹침이 아닙니다. 취소 칸은 검사하지 않습니다. 이 제약에 PostgreSQL 확장 `btree_gist`가 필요하며 마이그레이션이 만듭니다(되돌릴 때 확장은 남김).
- API 검사를 동시에 통과한 두 요청도 DB가 하나만 받습니다(테스트로 확인). 일정 API(유수환)는 이 위반을 409 `SCHEDULE_CONFLICT`로 바꿔 응답합니다.
- Action Item 1건당 확정 칸은 1개(부분 UNIQUE `uq_schedule_slots_one_confirmed_per_item`). 시간을 바꾸려면 취소(사유 필수) 후 새 칸을 만듭니다.
- `ends_at > starts_at`, 리뷰 칸만 `action_item_id`를 가짐(CHECK).

**OTHER 티켓** (마이그레이션 `3e8a1f6c2b90`, contracts §4.3)
- `error_code = 'OTHER'`인 행만 `created_stage`를 가지며(`ck_error_tickets_created_stage_only_for_other`), OTHER면 `created_by`·`ticket_reason`(빈 문자열 불가)이 필수이고 심각도는 `BLOCKING`입니다(`ck_error_tickets_other_needs_origin`).
- `created_stage`는 `ASSIGNEE`·`REVIEWER`만 허용합니다(2026-11-09 유수환 합의로 QA 단계 없음).
- OTHER 티켓의 `rule_id`·`rule_set_version`은 `HUMAN`입니다(규칙이 아니라 사람이 만든 티켓 표시).
- 마이그레이션을 되돌리면 OTHER 티켓 행을 지웁니다(개발 DB용). 만든 기록은 Audit Trail에 남습니다.
- 칸 이름 `reason` → `ticket_reason` (마이그레이션 `5c1d9e7a2f34`, 2026-11-09 최윤지 합의: 티켓을 만든 사유와 상태 변경 사유를 이름으로 구분).

## 2. 설계 규칙

- **코드 값은 VARCHAR + CHECK 제약**으로 저장합니다. PostgreSQL ENUM 타입은 값을 바꾸기 번거로운데, 값 목록 다수가 아직 PROPOSED라서입니다. 허용 값은 `backend/app/db/enums.py` 한 곳에서 관리합니다.
- **append-only는 DB가 강제합니다.**
  - `audit_events`: UPDATE·DELETE·TRUNCATE를 트리거로 거부합니다.
  - `release_approvals`: DELETE를 트리거로 거부합니다. 무효화는 `status = 'REVOKED'`로 남깁니다.
  - `front_room_results`: UPDATE·DELETE·TRUNCATE를 트리거로 거부합니다 (마이그레이션 `cb0941825acc`). 잘못 기록했으면 새 행으로 바로잡습니다. Action Item 상태(`AUDIT_READY`)는 바꾸지 않으며, 'AUDIT_READY 이후에만 기록(아니면 409)'은 기록 API(유수환)가 검사합니다.
  - 애플리케이션 코드에서 실수해도 기록이 지워지지 않습니다.
- **낙관적 잠금:** `action_items`, `error_tickets`, `people`은 `row_version` 컬럼으로 동시 수정을 감지합니다. 다른 사람이 먼저 저장했으면 나중 저장이 실패합니다. API에서 어떤 오류 코드로 응답할지는 TBD입니다.
- **시간**은 모두 `timestamptz`(UTC 저장)입니다.

## 3. 문서 메타데이터 시드

`backend/scripts/seed_documents.py`가 더미 메타데이터 엑셀(`backend/dummy_data/*.xlsx`)을 `documents`에 넣습니다.

| 원문 열 | 컬럼 | 변환 (PROPOSED) |
|---|---|---|
| 문서ID | `doc_key` | 그대로. `id`는 `doc_key`에서 UUIDv5로 계산 → 재실행해도 같은 ID |
| 문서번호 · 버전 · 문서명 · 문서유형 | `document_number` · `version` · `title` · `document_type` | 그대로 |
| (문서유형 + 문서번호로 계산) | `evidence_type_code` | 마스터 데이터의 `evidence_code_for(문서유형, 문서번호)` 결과 (증빙 유형 코드 12개 중 하나, [master-data.md](master-data.md)). 시드는 규칙을 다시 구현하지 않고 이 함수를 그대로 부릅니다 |
| 승인상태 | `approval_status` | 승인·합성 예시·개선 계획→`APPROVED` (합성 예시·개선 계획은 더미 README §6 제안 수용), 검토중→`IN_REVIEW`, 초안→`DRAFT`, 미승인→`UNAPPROVED` |
| 공개 구분 | `disclosure_class` | 내부·감사 공개 가능→`AUDIT_DISCLOSABLE`, 제한 공개→`RESTRICTED`, 내부 참고 전용→`INTERNAL_ONLY` |
| 효력 시작일 · 종료일 | `effective_from` · `effective_to` | 날짜. 종료일 공란은 NULL |
| 제품ID · Lot ID · 변경번호 | `product_code` · `lot_code` · `change_number` | '공통'·'해당 없음'은 NULL (특정 범위에 한정되지 않음) |
| 담당부서 · 담당 역할 | `owner_department` · `owner_role` | 그대로 (부서 코드 목록은 TBD) |
| (파일) | `sha256` · `file_name` | `DOC-xxx_*.docx` 파일이 있으면 SHA-256 계산, 없으면 NULL |

**인원 등록표·담당자 칸** (마이그레이션 `21110842795e`, [제안 문서](proposal-people-registry.md) 2026-11-06 합의)
- 내용(시연 인원 시드)과 관리자 API는 유수환, 테이블은 신예림입니다. 이름은 모두 합성입니다.
- 배정할 때 등록표 값을 `action_items.assignee_id`·`reviewer_id`에 **그대로 저장**합니다. 등록표가 바뀌거나 사람이 비활성화돼도 이미 배정된 Action Item은 자동으로 바뀌지 않습니다 (재배정은 `ASSIGNEE_CHANGED`).
- 자기 검토 금지(`assignee_id ≠ reviewer_id`)는 DB CHECK `ck_action_items_no_self_review`로 겁니다.
- **`ASSIGNED`부터 담당자·책임자 필수** (contracts §3.1): DB CHECK `ck_action_items_assignee_required_after_confirm` (마이그레이션 `4b1e0c7a9d21`, 배정 로직 유수환 #81 이후). `DRAFT`·`CONFIRMED`는 비어 있어도 됩니다. 상태 머신도 `ASSIGNED`로 바꿀 때 같은 조건을 먼저 검사해 알기 쉬운 409를 냅니다.
  - 마이그레이션은 위반하는 기존 행이 있으면 **멈춥니다** (담당자를 추측해 채우지 않음). 재배정하거나 개발 DB를 다시 만든 뒤 실행합니다.
  - 테스트에서 Action Item을 `ASSIGNED` 이후 상태로 직접 만들 때는 `tests/backend/support_people.py`의 `test_assignment(session)`을 함께 넣습니다 (테스트 전용 `t-assignee`·`t-reviewer`).
- 부서 코드·증빙 코드는 마스터 데이터(유수환)가 관리하므로 CHECK를 두지 않습니다 (`documents.evidence_type_code`와 같은 이유).

**Action Item 범위 칸** (`action_items.product_code`·`lot_code`·`change_number`, 마이그레이션 `d78f243e13c1`)
- 문서 쪽 NULL은 '공통', Action Item 쪽 NULL은 `DRAFT`에서 미확인, `CONFIRMED` 이후 '제한 없음'입니다 (contracts §3.1).
- '제한 없음' 확정은 상태 머신이 서버에서 확인하고 `ACTION_ITEM_CONFIRMED` payload에 남깁니다.

- 표에 없는 값이 나오면 시드가 **멈춥니다**(fail-closed). 새 값은 매핑을 합의한 뒤 추가합니다.
- **평가용 정답 라벨은 DB에 넣지 않습니다.** 대상 열은 시나리오 관계, 연결 Action Item, 정답셋 구분, 규칙 검증 기대값, 의도된 오류 유형입니다. Rule Engine이 정답을 보고 판정하는 일을 막기 위해서이며, 평가 코드는 엑셀에서 직접 읽습니다.
- `sha256`이 NULL인 문서(파일 없음)는 DocRef가 완성되지 않아 증빙 선택·공개 승인 대상이 될 수 없습니다.

## 4. 실행 방법 (로컬)

**pgvector 확장 (한 번만, 관리자 권한):** 앱 DB 계정은 관리자가 아니라서 확장을 직접 설치할 수 없습니다. DB를 준비할 때 관리자가 한 번 실행합니다. Docker Compose와 GitHub Actions에서는 pgvector 지원 이미지와 초기화 단계의 `CREATE EXTENSION IF NOT EXISTS vector`로 처리합니다(최윤지).

```bash
sudo -u postgres psql -d <db> -c "CREATE EXTENSION IF NOT EXISTS vector"       # 개발 DB
sudo -u postgres psql -d <test_db> -c "CREATE EXTENSION IF NOT EXISTS vector"  # 테스트 DB
```

확장이 없으면 마이그레이션이 `Must be superuser to create this extension` 오류로 멈춥니다.

```bash
cd backend
pip install -r requirements.txt
export DATABASE_URL="postgresql+psycopg://<user>:<password>@localhost:5432/<db>"
alembic upgrade head
python -m scripts.seed_documents --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --files dummy_data
```

테스트 (저장소 루트에서, **테스트 전용 DB**를 지정. 테이블을 지우고 다시 만듭니다):

```bash
TEST_DATABASE_URL="postgresql+psycopg://<user>:<password>@localhost:5432/<test_db>" pytest tests/backend
```

## 5. 아직 정하지 않은 것

| 항목 | 관련 담당 |
|---|---|
| 승인상태·공개 구분 코드 값 확정 (contracts §9 "문서 접근 등급 값 형식") | 최윤지, 신예림 |
| AuditSession·EvidenceSelection 상태 값 | 전원 |
| 더미 데이터 저장 경로 확정 (현재 `backend/dummy_data/`) | 전원 |
| Required Evidence Matrix 형식과 Rule Engine REQ-01을 `evidence_type_code` 기준으로 바꿀지 | 유수환, 신예림 |
