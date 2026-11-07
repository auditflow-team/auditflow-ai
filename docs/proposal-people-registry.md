# 제안 — 인원 등록표를 DB + 관리자 등록으로 (P4 변경)

| | |
|---|---|
| 작성 | 유수환 |
| 상태 | **합의** (2026-11-06, 유수환·신예림·최윤지) — contracts §1·§2·§3·§4.5·§6.1·§8·§9에 반영 |
| 바꾸는 것 | [proposal-assignment-front-room.md](proposal-assignment-front-room.md) P4 "인원 등록표 = Python 모듈" |
| 바꾸지 않는 것 | 배정할 때 담당자·책임자 값을 Action Item에 저장 (등록표가 바뀌어도 이미 배정된 Action Item은 안 바뀜), 상태 머신, 검색 ACL이 역할과 분리된다는 원칙 |

## 1. 왜 바꾸나

감사 도중에 SME가 추가되거나 책임자가 바뀌는 일이 잦습니다. Python 모듈이면 그때마다 코드 수정 → PR → 재시작이 필요합니다. 그래서 **DB 테이블에 두고, 서버 관리자(`ADMIN`)가 요청을 받아 바로 등록·수정**하게 합니다.

```
요청 (예: "Validation SME 1명 추가")
   │
   ▼
ADMIN ──관리자 API──▶ people / default_assignees 테이블 ──▶ 다음 배정부터 반영
                         │                                (이미 배정된 Action Item은 그대로)
                         └─▶ PERSON_* / DEFAULT_ASSIGNEE_CHANGED 기록 (변경 전후 값)
```

## 2. 스키마 (마이그레이션: 신예림)

**`people`**

| 칸 | 설명 |
|---|---|
| `person_id` (PK) | `actor_id`와 같은 값 |
| `name` | 화면 표시 이름 |
| `department_code` | `QA` · `VALIDATION` · `PRODUCTION` ([master-data §3](master-data.md#3-부서-매핑--departments_forevidence_codes)) |
| `roles` | §1 역할 값, 여러 개 |
| `reviewer_id` | → `people`. 이 사람이 담당자일 때의 책임자. **본인 불가** (DB CHECK) |
| `backup_id` | → `people`. 선택 |
| `active` | 삭제하지 않고 비활성화만 |
| `row_version` | 동시 수정 방지. 수정 요청에 함께 보내고, 다르면 409 |
| 생성·수정 시각 | |

**`default_assignees`**: `evidence_type_code`(PK) → `person_id`. 증빙 코드마다 기본 담당자 1명 (기존 P4의 "기본 담당자 표").

검사 규칙 (관리자 API, 유수환):
- `ASSIGNEE` 역할이 있으면 `reviewer_id` 필수. 책임자는 `REVIEWER` 역할이 있고 활성인 사람.
- 기본 담당자는 `ASSIGNEE` 역할이 있고 활성이며, 그 증빙 코드의 매핑 부서([master-data §3](master-data.md#3-부서-매핑--departments_forevidence_codes))에 속한 사람.

## 3. 권한

```
모든 API 요청
   │
   ▼ 공통 확인 함수 (신예림)  미등록 · 비활성 · 요청 role이 등록 역할에 없음 → 403 (fail-closed)
   │
   ├─ 업무 API: 역할별 행동 권한 (§1)
   ├─ 검색 API: 위 확인 통과 후 사용자별 검색 허용 등급으로 계산 (§5-A, 역할과 분리 — 변경 없음)
   └─ 관리자 API: ADMIN만
```

- **`ADMIN`** 역할을 새로 둡니다. **인원 관리와 기본 담당자 표 수정만** 할 수 있고, 문서 열람·검색·업무 행동 권한은 없습니다.
- 기본 담당자 표도 **ADMIN만** 고칩니다 (권한을 한 곳에 모음, 신예림 추천).
- 검색 허용 등급은 `people`의 칸이 아닙니다. 사용자별 검색 권한 정책은 지금처럼 따로 둡니다 (§9 TBD 그대로).

## 4. 비활성화와 재배정

| 상황 | 처리 |
|---|---|
| 열린 Action Item의 담당자·책임자를 비활성화 | **허용.** 그 사람은 403으로 행동할 수 없음 |
| → 그 Action Item | 상태값은 그대로. 조회할 때 **`needs_reassignment`**(담당자나 책임자가 비활성이면 `true`)를 **계산해서** 보여줌. 상태 머신은 바꾸지 않음 |
| → 재배정 | 평소 담당자 변경은 지금처럼 **현재 담당자 본인만**. 담당자나 책임자가 **비활성일 때만 `BACK_ROOM_LEAD`가 재배정** (서버가 확인). 책임자만 비활성이면 담당자는 그대로 두고 책임자를 담당자의 현재 등록 책임자로 다시 지정. 모두 `ASSIGNEE_CHANGED`(사유 포함) |
| 인원 표 안에서 다른 사람의 `reviewer_id`·`backup_id`이거나 기본 담당자인 사람을 비활성화 | **422 `PERSON_IN_USE`** — 먼저 바꾼 뒤 비활성화 (응답에 참조하는 사람·코드 목록) |
| 배정할 때 기본 담당자가 비활성 | 자동으로 다른 사람에게 배정하지 않고 **409 `DEFAULT_ASSIGNEE_UNAVAILABLE`** |
| `row_version` 불일치 | **409 `ROW_VERSION_CONFLICT`** |

## 5. 기록 (§6.1)

| 이벤트 | payload |
|---|---|
| `PERSON_REGISTERED` | 등록한 값 |
| `PERSON_UPDATED` | 변경 전·후 값 |
| `PERSON_DEACTIVATED` | 변경 전 값, 사유 |
| `DEFAULT_ASSIGNEE_CHANGED` | 증빙 코드, 이전·새 담당자 |

이벤트 이름의 코드 등록은 신예림, 기록 호출은 관리자 API(유수환)가 합니다.

## 6. 처음 인원 데이터 (시연용)

내용은 유수환이 데이터 파일로 만들고, 문서 시드와 같은 방식으로 넣습니다. **`person_id` 기준으로 덮어쓰므로 다시 돌려도 결과가 같습니다.** 이름은 모두 합성입니다.

> **구현 (2026-11-06):** 데이터 [`backend/app/demo_people.py`](../backend/app/demo_people.py), 넣는 스크립트 `backend/scripts/seed_people.py` (`python -m scripts.seed_people`). 넣기 전에 계약 규칙을 검사하고, 맞지 않으면 아무것도 넣지 않습니다.
> **MVP 범위 (2026-11-06 팀 합의):** 관리자 인원 등록 API와 `ADMIN` 사용은 향후 고도화입니다. 그래서 **`admin-1`은 넣지 않고 9명**만 넣습니다. MVP에서 인원을 바꾸려면 데이터 파일을 고치고 시드를 다시 돌립니다 (빼는 사람은 `--deactivate-missing`으로 비활성화, 삭제 없음).
> 역할: 문서 승인은 책임자(`qa-1`)·QA 최종(`head-1`, 담당자·책임자와 다른 사람), 배정·일정 관리는 승인 권한이 없는 `lead-1`.

| `person_id` | 이름 | 부서 | 역할 | 책임자 |
|---|---|---|---|---|
| `qa-1` | 이서연 | QA | REVIEWER, QA | `head-1` |
| `qa-2` | 박민준 | QA | ASSIGNEE | `qa-1` |
| `val-1` | 김도윤 | VALIDATION | ASSIGNEE | `qa-1` |
| `val-2` | 정하은 | VALIDATION | ASSIGNEE | `qa-1` |
| `prd-1` | 한지호 | PRODUCTION | ASSIGNEE | `prd-2` |
| `prd-2` | 오수아 | PRODUCTION | REVIEWER | — |
| `scribe-1` | 윤재민 | QA | SCRIBE | — |
| `lead-1` | 서지우 | QA | BACK_ROOM_LEAD, SCHEDULER | — |
| `head-1` | 최현우 | QA | QA_HEAD, REVIEWER, QA | — |
| ~~`admin-1`~~ | ~~시스템 관리자~~ | — | ADMIN | MVP에서 제외 (향후 고도화) |

기본 담당자 (초안):

| 증빙 코드 | 기본 담당자 |
|---|---|
| SOP · CHANGE_CONTROL · DEVIATION · CAPA · QI · OTHER | `qa-2` |
| VALIDATION · STABILITY · CALIBRATION | `val-1` |
| MBR · COA · TRAINING | `prd-1` |

- `qa-1`, `val-1`은 기존 테스트가 쓰는 ID와 같습니다.
- 시연에서 검색하려면 이 인원들이 **검색 허용 등급 표**에도 있어야 합니다 (지금은 `demo-user`, `demo-limited`만 있음, `app/governance/acl.py`). 검색 권한은 인원 표와 분리하는 계약이라, 표에 추가하는 것은 신예림·최윤지 작업입니다.

## 7. 관리자 화면

~~MVP에서는 FastAPI가 자동으로 만드는 API 문서 화면(`/docs`)을 관리자 도구로 씁니다.~~

**변경 (2026-11-06 범위 결정, [ADR-011](architecture-decisions.md#adr-011-mvp-개발-범위--인증권한-관리-고도화-제외-핵심-업무-흐름-유지))**: 관리자 API와 인원 관리 화면은 **향후 고도화**로 넘깁니다. MVP에서는 시드 데이터(`backend/app/demo_people.py`)를 고치고 `python -m scripts.seed_people`을 다시 실행해 인원·기본 담당자를 바꿉니다.

## 8. 작업 순서

| 순서 | 작업 | 담당 |
|---|---|---|
| 1 | 이 문서 + contracts 갱신 병합 | 유수환 |
| 2 | 마이그레이션: `people` → `default_assignees` → Action Item 담당자·책임자 칸 | 신예림 |
| 3 | 공통 확인 함수(미등록·비활성·역할 불일치 403), 이벤트 이름 등록 | 신예림 |
| 4 | ~~관리자 API (인원·기본 담당자 표)~~ → 고도화 (ADR-011). 시연 인원 시드 데이터(#72), 배정 로직이 `default_assignees`를 읽도록(#81) — 완료 | 유수환 |
| 5 | Action Item 조회에 `needs_reassignment`, `BACK_ROOM_LEAD` 재배정 | 유수환 (Action Item API) + 신예림 (서버 권한 확인) |
| 6 | 검색 허용 등급 표에 시연 인원 추가 | 신예림, 최윤지 |
