# 역할 및 담당 영역

누가 어떤 기능을 책임지는지, 그리고 **어디까지가 담당자 자율이고 어디부터가 팀 합의 대상인지**를 정의합니다.
모듈 간 연결 계약은 [contracts.md](contracts.md), 용어는 [glossary.md](glossary.md)를 참고합니다.

표기: **CONFIRMED** 팀 확정 · **PROPOSED** 제안(합의 전) · **TBD** 미결정

---

## 1. 기본 원칙

- **담당 영역 안의 구현은 담당자 자율**입니다. 화면 구성, 컴포넌트 구조, 내부 함수·클래스, 알고리즘, 내부 DB 설계, 라이브러리 사용 방식은 담당자가 정합니다.
- **다른 담당자에게 영향을 주는 것만 팀 합의 대상**입니다. 대상은 [contracts.md](contracts.md)에 정의된 연결 지점과 아래 §6의 공통 파일입니다.
- 확정된 업무 요구사항과 안전 규칙([contracts.md §0](contracts.md#0-업무-요구사항과-안전-규칙))은 구현 방식과 상관없이 지킵니다.

## 2. 역할 — CONFIRMED

| 팀원 | 역할 | 핵심 책임 |
|---|---|---|
| **유수환** | 기획·UX 리드 | 공통 화면·UX, Back Room 공통 틀, Action Item 추출, 부서 매핑, ZIP Export, 도메인 데이터, 합성 데이터 최종 검수, E2E 시연 시나리오 |
| **최윤지** (`bblue6`) | AI 검색·평가·인프라 | 문서 파싱·색인, Hybrid RAG 검색, 검색 평가, APScheduler, Docker Compose, GitHub Actions, GitHub 저장소 운영 |
| **신예림** | 데이터 신뢰·거버넌스 / DB 오너 | DB 스키마·Alembic, Rule Engine, Error Ticket, 상태 머신, QA 승인, Release Gate, ACL, 파일 열람, Audit Trail |

합성 문서는 세 명이 나눠 작성하고, **유수환이 최종 검수**합니다.

## 3. 기능별 담당 — CONFIRMED

### 유수환
| 구분 | 기능 |
|---|---|
| Frontend | 와이어프레임, 공통 레이아웃, Front Room, Command Center, Ready & Schedule, Post-Audit, QA Head 종료 및 ZIP 다운로드 UI, Back Room 공통 틀 |
| Backend | LLM(기본 GPT-5.4-mini) Action Item 구조화 추출, 마스터 데이터 대조·중복 검사, Python 규칙 기반 부서 매핑, ZIP Export API |
| Data/Domain | 증빙 유형 목록, 부서 매핑표, 필수 증빙표의 도메인 내용, 합성 문서 템플릿, 합성 데이터 최종 검수, E2E 시연 시나리오 |

### 최윤지
| 구분 | 기능 |
|---|---|
| Frontend | Back Room 검색 결과 패널, PDF 검색 결과 열람 UI |
| Backend/AI | PDF/DOCX 파싱, 구조 단위 청킹, Contextual Retrieval 문맥 생성, BM25·BGE-M3·RRF·Reranker, ACL 허용 범위 내 검색, 검색 API, AI 서비스 컨테이너, APScheduler 알림·에스컬레이션, (선택) LangGraph |
| Evaluation/Infra | Gold Set 관련성 라벨, Gold Set 시험셋 분리·동결, E0/E1/E2 검색 평가, Docker Compose, GitHub Actions, GitHub 저장소 운영 |

### 신예림
| 구분 | 기능 |
|---|---|
| Frontend | Back Room 증빙 선택·제외·첨부·제출 패널, Rule Engine 검증 결과 패널, Error List & QA Review |
| Backend/DB | PostgreSQL 스키마, SQLAlchemy 모델, Alembic 마이그레이션, Python Rule Engine, Required Evidence Matrix 적용, Error Ticket, Context Checker, 업무 상태 머신, QA 승인 API, Release Gate, ACL·권한 검사, 파일 열람 API, Audit Trail |
| Evaluation | Gold Set 적격성 라벨, 오류 주입 시나리오, 규칙 탐지 Precision/Recall, 차단·재검증·보안 테스트 |

### 담당 미정 — TBD
| 기능 | 비고 |
|---|---|
| 감사 요청 접수 API | PROPOSED: 유수환 (Front Room과 연결) |
| Audit Session 생성 API | 세션 시작 방식이 TBD |
| QA Head 감사 종료 API | PROPOSED: 신예림 (상태 머신) / UI는 유수환 |
| Ready & Schedule, Post-Audit 백엔드 | UI는 유수환, 알림은 최윤지. **Ready & Schedule API는 유수환 (PROPOSED, 2026-11-06, contracts §3.4)**, 일정 테이블 마이그레이션은 신예림. Post-Audit API 담당 TBD |

## 4. 폴더 담당

현재 저장소의 최상위 폴더 기준입니다. **폴더 안의 구조는 담당자 자율**입니다.

| 폴더 | 담당 |
|---|---|
| `frontend/` | 공용 (유수환: 공통 레이아웃·페이지 / 최윤지: 검색·열람 패널 / 신예림: 증빙·검증·QA 패널) |
| `backend/` | 공용 (유수환: Action Item·부서 매핑·ZIP Export / 최윤지: 검색 API·스케줄러 / 신예림: DB·거버넌스 전체) |
| `ai/` | 최윤지 |
| `infra/`, `.github/workflows/` | 최윤지 |
| `tests/` | 공용 (E2E: 유수환 / 차단·보안: 신예림 / 검색 평가: 최윤지) |
| `docs/` | 공용 (§6 공통 파일) |

**공용 폴더의 하위 경로 등록** — PROPOSED
- `frontend/`, `backend/`, `tests/`처럼 여러 명이 쓰는 폴더는, 각 담당자가 첫 코드를 만들 때 자기 하위 경로를 아래 표에 등록합니다. 경로 이름과 내부 구조는 담당자가 정합니다.
- 다른 담당자가 등록한 경로 안에는 파일을 만들지 않습니다.

| 하위 경로 | 담당 | 등록일 |
|---|---|---|
| `frontend/` 기반 설정 (`package.json`, `vite.config.ts`, `tsconfig*.json`, `index.html`, `components.json`, `src/main.tsx`, `src/index.css`) | 공용 (초안: 유수환) | 2026-11-04 |
| `frontend/src/shared/` (계약 타입, API 클라이언트, UI 기본 컴포넌트) | 공용 (초안: 유수환) — §6 참고 | 2026-11-04 |
| `frontend/src/app/`, `frontend/src/pages/`, `frontend/src/mocks/` | 유수환 | 2026-11-04 |
| `frontend/src/features/{front-room,action-items,back-room-frame,room-status,schedule}/` | 유수환 | 2026-11-04 |
| `frontend/src/features/command-center/`, `frontend/src/features/office-floor/`, `docs/command-center.md` | 유수환 | 2026-11-09 |
| `frontend/src/features/post-audit/` (감사 종료·ZIP Export 화면, 종료 API는 신예림) | 유수환 | 2026-11-10 |
| `backend/app/export/`, `backend/app/api/export.py`, `tests/backend/export/`, `tests/backend/api/test_export_api.py` (ZIP Export, Release Gate는 호출만) | 유수환 | 2026-11-10 |
| `backend/app/api/front_room.py`, `tests/backend/api/test_front_room_result_api.py` (Front Room 결과 기록·조회, 테이블은 신예림) | 유수환 | 2026-11-10 |
| `backend/scripts/seed_demo_progress.py`, `tests/backend/db/test_seed_demo_progress_with_db.py` (시연 준비 — 다른 담당자 함수는 호출만) | 유수환 | 2026-11-10 |
| `backend/dummy_data/` | 유수환 (합성 문서 최종 검수. 문서 작성은 세 명 공동) | 2026-11-05 |
| 모듈 설명 문서: `docs/e2e-demo-scenario.md` (E2E 시연·평가 시나리오), `tests/e2e/` | 유수환 | 2026-11-05 |
| `backend/app/db/` (모델·enum·세션), `backend/alembic/`, `backend/alembic.ini` | 신예림 | 2026-11-05 |
| `backend/scripts/seed_documents.py` | 신예림 | 2026-11-05 |
| `tests/backend/db/` | 신예림 | 2026-11-05 |
| `backend/app/governance/`, `backend/scripts/evaluate_rules.py`, `backend/scripts/evaluate_context.py`, `backend/scripts/inject_errors.py`, `tests/backend/rules/`, `tests/backend/governance/` | 신예림 | 2026-11-05 |
| 모듈 설명 문서: `docs/db-schema.md`, `docs/rule-engine.md`, `docs/audit-trail.md`, `docs/state-machine.md`, `docs/release-gate.md`, `docs/evidence.md`, `docs/context-checker.md`, `docs/queries.md`, `docs/acl.md` | 신예림 | 2026-11-05 |
| `backend/requirements.txt`, `backend/scripts/__init__.py`, `tests/backend/conftest.py`, `tests/backend/support_people.py`(테스트용 담당자·책임자) | 공용 (처음 추가: 신예림) | 2026-11-05 |
| `backend/app/master_data.py`, `tests/backend/master_data/`, 모듈 설명 문서 `docs/master-data.md` | 유수환 | 2026-11-05 |
| 제안 문서: `docs/proposal-assignment-front-room.md` (합의 전, 합의 후 contracts.md로 옮김) | 유수환 | 2026-11-05 |
| 제안 문서: `docs/proposal-people-registry.md` (P4 변경, 합의 내용은 contracts.md에 반영) | 유수환 | 2026-11-06 |
| 시연 인원 시드: `backend/app/demo_people.py`, `backend/scripts/seed_people.py`, `tests/backend/master_data/test_demo_people.py`, `tests/backend/db/test_seed_people_with_db.py` | 유수환 | 2026-11-06 |
| 시연 감사 세션 시드: `backend/scripts/seed_demo_session.py`, `tests/backend/db/test_seed_demo_session_with_db.py` | 유수환 | 2026-11-06 |
| `backend/app/main.py`, `backend/app/api/__init__.py`·`deps.py`·`errors.py`·`health.py`, `tests/backend/api/test_app.py` (공통 API 앱, [ADR-010](architecture-decisions.md#adr-010-backend-공통-api-앱-구조와-담당자별-라우터)) | 공용 (처음 추가: 신예림) | 2026-11-05 |
| `backend/app/api/<영역>.py` 라우터 | 각 담당자. 처음 만들 때 이 표에 등록 | — |
| `backend/app/api/schedule.py`, `tests/backend/api/test_schedule_api.py` (일정 API, contracts §3.4) | 유수환 | 2026-11-09 |
| `backend/app/api/governance.py`, `tests/backend/api/test_governance_api.py`, `tests/backend/api/test_audit_events_api.py`, `tests/backend/api/test_document_file_api.py`, `tests/backend/api/test_document_presentation_api.py`, `tests/backend/api/test_precheck_api.py` | 신예림 | 2026-11-05 |
| `frontend/src/features/evidence/` (증빙·검증·QA 패널), `backend/scripts/export_evidence_mock.py` | 신예림 | 2026-11-05 |
| `backend/app/api/page_source.py` (PDF 파서 연결) | 공용 (처음 추가: 신예림, 파서는 최윤지) | 2026-11-05 |
| `backend/app/action_items/`, `backend/scripts/evaluate_extraction.py`, `tests/backend/action_items/` | 유수환 | 2026-11-05 |
| 배정 설명 문서 `docs/assignment.md` | 유수환 | 2026-11-06 |
| `backend/app/api/people.py`(인원 조회, 읽기 전용), `tests/backend/api/test_people_api.py`, `tests/backend/api/test_reassign_api.py` | 유수환 | 2026-11-09 |

## 5. 담당자 자율 영역

아래 항목은 팀 합의 없이 담당자가 정합니다. 단, 그 결과가 [contracts.md](contracts.md)의 연결 계약을 바꾸게 되면 팀 합의 대상이 됩니다.

| 항목 | 예시 |
|---|---|
| UI/UX와 화면 표시 방식 | 레이아웃, 문구, 시각화, 상호작용 |
| Frontend 컴포넌트·Props 구조 | 컴포넌트 분리, 상태 관리 방식 |
| 모듈 내부 함수·클래스 구조 | 서비스·리포지토리 분리, 파일 구성 |
| 검색 알고리즘 세부 구현 | 청킹 단위, 가중치, RRF 파라미터, Reranker 적용 범위 (최윤지) |
| Rule Engine 내부 구현 | 규칙 표현 방식, 실행 순서, Context Checker 구현 (신예림) |
| 외부에 노출되지 않는 DB 세부 설계 | 내부 컬럼, 인덱스, 정규화 수준 (신예림) |
| 내부 기술 선택 | 기술 스택 안에서의 사용 방식. 새 기술 추가는 [CLAUDE.md](../CLAUDE.md) 규칙 11을 따름 |

## 6. 팀 합의가 필요한 변경

| 대상 | 합의할 사람 |
|---|---|
| [contracts.md](contracts.md)에 있는 API 데이터 구조, 인터페이스 입출력, 공통 식별자, 상태·오류 코드, 권한·승인·감사 기록 연동 조건 | 해당 연결 지점의 제공자와 사용자 |
| 다른 모듈이 읽는 DB 테이블과 필드 ([contracts.md §8](contracts.md#8-db-연동-규칙)) | 신예림 + 사용하는 담당자 |
| Back Room 틀과 패널 사이에 주고받는 데이터 ([contracts.md §5-E](contracts.md#e-back-room-틀과-패널)) | 유수환, 최윤지, 신예림 |
| 공통 파일: `docs/contracts.md`, `docs/glossary.md`, `docs/ownership.md`, `CLAUDE.md`, `.env.example`, `.gitignore`, 루트 설정 파일 | 전원 |
| 여러 담당자가 함께 import하는 코드 (만들어지면 이 표에 추가) | 사용하는 담당자 전원 |
| ↳ `frontend/src/shared/` (contracts.md를 옮긴 타입, `/api/v1` 클라이언트, UI 기본 컴포넌트) | 유수환, 최윤지, 신예림 |
| ↳ `frontend/src/features/back-room-frame/BackRoomContext.ts` (Back Room 틀 → 패널 데이터, contracts §5-E) | 유수환, 최윤지, 신예림 |

합의는 PR을 만들기 전에 하고, 합의한 변경은 **같은 PR에서 해당 문서를 갱신**합니다. 리뷰어는 지정하지 않습니다.

## 7. DB Migration 관리 — CONFIRMED

- SQLAlchemy 모델과 Alembic 마이그레이션은 **신예림만** 만들고 병합합니다.
- 다른 담당자가 테이블이나 필드가 필요하면 필요한 데이터와 이유를 신예림에게 요청합니다. 신예림이 반영하면 요청자에게 알립니다.
- Alembic head는 1개로 유지하고, 이미 `main`에 병합된 마이그레이션은 수정하지 않습니다.
- 검색용 데이터(청크, 임베딩 등)는 **최윤지가 필요한 데이터를 정의**하고, **신예림이 마이그레이션을 만듭니다**.

## 8. 공유 데이터

| 데이터 | 규칙 |
|---|---|
| 합성 문서 | 세 명이 나눠 작성하고 유수환이 최종 검수합니다. v1(109건)은 `backend/dummy_data/`에 있으며, 저장 경로는 **PROPOSED**입니다 ([ADR-009](architecture-decisions.md#adr-009-합성-문서-더미-v1-109건과-저장-위치)). 메타데이터 정본은 같은 폴더의 xlsx입니다. `.gitignore`가 최상위 `/data/`를 무시하므로, 커밋할 합성 데이터는 그 경로에 두지 않습니다. |
| 마스터 데이터 (증빙 유형, 부서 매핑표, Required Evidence Matrix) | 도메인 내용은 유수환이, Rule Engine 적용은 신예림이 맡습니다. 두 사람이 함께 쓰는 **데이터 형식은 TBD**입니다. |
| Gold Set | 관련성 라벨은 최윤지, 적격성 라벨은 신예림이 만듭니다. 시험셋은 분리 후 동결하며, 바꾸려면 두 사람이 모두 동의하고 [ADR](architecture-decisions.md)에 기록합니다. 초안(48건, `dev`/`holdout` 분리)이 `backend/dummy_data/` xlsx의 Gold Set 시트에 있으며, **라벨 담당자 검토 전**입니다. 저장 경로와 형식은 **TBD**입니다. |

## 9. GitHub 저장소 관리 — CONFIRMED

- 담당: **최윤지 (`bblue6`)**. 저장소 설정, 협업자 관리, GitHub Actions 운영을 맡습니다.
- PR은 작성자가 테스트 결과를 확인한 뒤 직접 병합합니다. 리뷰어 지정, 리뷰 승인, 관리자 확인은 필요하지 않습니다. 다른 담당자의 영역이나 공통 계약을 바꾸는 경우에는 PR을 만들기 전에 해당 담당자와 합의합니다. ([§10](#10-다른-담당자의-모듈을-수정해야-할-때), [§6](#6-팀-합의가-필요한-변경))
- Private 무료 플랜이라 브랜치 보호를 쓸 수 없으므로, main 보호는 규칙으로 지킵니다. ([ADR-005](architecture-decisions.md#adr-005-main-브랜치-보호-방식))

## 10. 다른 담당자의 모듈을 수정해야 할 때

1. 직접 고치기보다 **담당자에게 요청**하는 것이 기본입니다.
2. 직접 고쳐야 한다면, 담당자에게 무엇을 왜 바꾸는지 먼저 알리고 동의를 받습니다. 그런 다음 영향 범위를 PR에 적고, 작성자가 테스트 결과를 확인한 뒤 병합합니다.
3. 담당자의 테스트를 삭제하거나 우회하지 않습니다.
4. Claude Code는 다른 담당자의 파일을 고쳐야 할 것 같으면 **수정하지 않고 먼저 사용자에게 알립니다.**

## 11. 공통 Git·코딩 규칙 — CONFIRMED

| 대상 | 규칙 |
|---|---|
| Python 함수·변수 / 클래스 | `snake_case` / `PascalCase` |
| TypeScript 함수·변수 / React 컴포넌트 | `camelCase` / `PascalCase` |
| DB 테이블·컬럼 | `snake_case` |
| Enum 값 | `UPPER_SNAKE_CASE` |
| API JSON 필드 | `snake_case` (PROPOSED, [contracts.md §1](contracts.md#1-공통-식별자와-형식)) |
| Git | feature 브랜치에서 작업 → PR로 병합. main 직접 push, main 히스토리 변경, force push 금지. 상세 규칙은 [CLAUDE.md](../CLAUDE.md) |
| PR | 테스트 결과와 연결 계약(API·DB) 영향을 적음 ([PR 템플릿](../.github/pull_request_template.md)) |
