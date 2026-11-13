# AuditFlow AI

> **ONE REQUEST, ONE TRACE**

AI-powered medical device audit response platform with evidence-grounded RAG, action tracking, and QA approval workflows.

> ⚠️ **SIMULATION / NOT FOR REGULATORY USE** — 합성 데이터 기반 시뮬레이션이며, 실제 규제 업무용 제품이 아닙니다.

| | |
|---|---|
| 팀명 | 감사합니다 |
| 프로젝트명 | AuditFlow AI |
| 저장소 | https://github.com/auditflow-team/auditflow-ai |
| 현재 단계 | **MVP 구현 중** (2026-11-10) — 감사 요청부터 Front Room 결과 기록, 감사 종료·ZIP Export까지 핵심 흐름의 API·화면이 main에 병합됨 ([§2](#2-주요-기능-구현-현황)) |

> 📌 이 README는 개발이 진행되면서 계속 바뀝니다. 기술 스택과 업무 흐름은 확정된 것이 아니라 **설계안**이며, 바뀐 내용과 이유는 [docs/architecture-decisions.md](docs/architecture-decisions.md)에 기록합니다.

---

## 0. 개발 시작 전에 읽을 문서

| 순서 | 문서 | 내용 |
|:---:|---|---|
| 1 | [CLAUDE.md](CLAUDE.md) | 공통 협업 규칙 (Claude Code가 따르는 규칙) |
| 2 | [docs/ownership.md](docs/ownership.md) | 역할, 담당 영역, 담당자 자율 범위 |
| 3 | [docs/contracts.md](docs/contracts.md) | 모듈 간 연결 계약 (API 데이터, 인터페이스, 공통 코드) |
| 4 | [docs/glossary.md](docs/glossary.md) | 용어 정의 |
| 5 | [docs/architecture-decisions.md](docs/architecture-decisions.md) | 설계 결정 기록 (ADR) |
| 6 | [backend/dummy_data/README.md](backend/dummy_data/README.md) | 합성 문서 더미 109건 — 시나리오, 메타데이터, Gold Set 초안 |

## 1. 프로젝트 목적

의료기기 감사 대응에서는 하나의 감사 요청이 여러 Action Item으로 나뉘고, 여러 부서와 증빙 문서, 검토 절차를 거칩니다. 이 과정에서 근거가 불분명한 응답이나 승인되지 않은 문서의 외부 제출, 누가 언제 무엇을 했는지 알 수 없는 문제가 생기기 쉽습니다.

AuditFlow AI는 의료기기 제조기업의 감사 대응 업무를 **합성 데이터로 시뮬레이션**하며, **하나의 감사 요청을 접수부터 ZIP Export까지 하나의 추적 경로로 관리**하는 것을 목표로 합니다.

### 신뢰성 목표 (설계가 바뀌어도 유지)

- **증빙 근거 확인** — 응답은 확인 가능한 증빙에 근거해야 하며, 근거 위치를 추적할 수 있어야 합니다.
- **미승인 문서 외부 공개 방지** — QA 공개 승인을 거치지 않은 문서는 외부로 나가지 않습니다. 모든 외부 공개는 **Release Gate**를 거칩니다.
- **중요 작업 이력 추적** — 주요 업무 이벤트는 **Audit Trail**에 append-only로 기록합니다.

### 핵심 설계 원칙

- LLM은 Action Item 추출과 색인용 Contextual 문맥 생성에만 사용하며, 규제 적합성, 공개 승인, QA 판단을 직접 결정하지 않습니다.
- **검색 관련성 ≠ 증빙 적격성 ≠ 공개 승인** ([용어집](docs/glossary.md#2-반드시-구분할-개념))
- `AUDIT_READY` ≠ `APPROVED_FOR_RELEASE`, QA 공개 승인 ≠ QA Head 감사 종료
- 로그인·회원가입 화면은 없습니다. 화면 상단의 **시연용 역할 전환**으로 사람·역할을 고르고, 서버가 인원 등록표와 대조합니다 (#78·#88, [ADR-011](docs/architecture-decisions.md#adr-011-mvp-개발-범위--인증권한-관리-고도화-제외-핵심-업무-흐름-유지)). 실제 인증은 MVP 범위 밖입니다.

## 1-1. 합성 데이터와 시연 시나리오 (v1, 초안)

> 상세: [backend/dummy_data/README.md](backend/dummy_data/README.md) · 결정 기록: [ADR-009](docs/architecture-decisions.md#adr-009-합성-문서-더미-v1-109건과-저장-위치) (검토 중)

| 항목 | 내용 |
|---|---|
| 감사 건 | `AUD-2026-01` — 하루 감사 1회 |
| 메인 시나리오 | 원자재 변경 **CHG-2507**의 Validation · Stability · Deviation 확인 |
| 기준 범위 | 제품 **P-01** · Lot **L-2507** · 변경 **CHG-2507** |
| 합성 문서 | PDF 109건 — SOP 20, 변경관리 15, Validation 20, Stability 15, Deviation 17, CAPA 6, MBR 5, 기타 8, QI 3 |
| 함정 문서 | 규칙 검증 기대값 `FAIL` 23건 — 구버전, 미승인, 제품·Lot·변경번호 불일치, 공개 제한, 첨부 누락 |
| 평가 데이터 | RAG 질문 예시 Q01~Q19, Gold Set **v2** 48건 (`dev` 30 / `holdout` 18, PR #99 감사관 문서 요청형) — dev 4문항 라벨 검토 대기 |
| 위치 | `backend/dummy_data/` (PROPOSED) — 메타데이터 정본은 같은 폴더의 xlsx |

## 2. 주요 기능 (구현 현황)

> 2026-11-10 main 기준입니다. "병합됨"은 코드가 main에 들어갔다는 뜻이고, 성능·정확도 수치는 측정한 것만 적습니다. 장면별 상세는 [docs/e2e-demo-scenario.md §7](docs/e2e-demo-scenario.md)에 있습니다.

| 기능 | 설명 | 담당 | 상태 |
|---|---|---|---|
| 문서 파싱·색인 | 합성 PDF 파싱, 구조 단위 청킹, Contextual 문맥 생성 (합성 문서 v1은 PDF만 있음) | 최윤지 | 병합됨 (#55·#75·#83·#87·#91) |
| 감사 요청 접수 (Front Room) | 감사 요청 등록, 요청한 감사관 선택 | 유수환 | 병합됨 (#85) · 대화 메시지는 저장 API 없음 (브라우저 메모리) |
| Action Item 추출 | LLM Structured Outputs 추출(기본 GPT-5.4-mini, ADR-016 검토 중), 사용자 확인 | 유수환 | 병합됨 (#40) · 실제 LLM 정확도 미측정 |
| 부서 매핑·배정 | Python 규칙 기반 담당 부서 매핑, 담당자·책임자 자동 배정 | 유수환 | 병합됨 (#81·#82·#93) |
| 담당자 변경·재배정 | 담당자 본인 변경, 비활성 인원 재배정 (Back Room Lead) | 유수환 | 병합됨 (#109·#118) |
| Hybrid RAG 검색 | ACL 허용 범위 안에서 BM25 + BGE-M3 + RRF + Reranker 검색, Back Room 검색 패널 | 최윤지 | 병합됨 · 실제 HTTP E2E 17/17 (#94) |
| 증빙 선택·제출 (Back Room) | 증빙 선택, 제외, 제출, 미리 검사 배지 | 신예림 | 병합됨 (#33·#41·#74·#80 등) |
| Rule Engine 검증 | Required Evidence Matrix, Context Checker 기반 검증 | 신예림 | 병합됨 |
| Error Ticket | 오류 티켓 관리 및 재검증 | 신예림 | 병합됨 |
| QA Review · Release Gate | 책임자 검토, 문서 버전별 공개 승인·무효화, 공개 직전 차단 검사 | 신예림 | 병합됨 (#98 최소 역할 검사 포함) |
| ACL · 요청 주체 확인 | 역할·부서 기반 접근 제어, 모든 API에서 미등록·비활성·역할 불일치 403 | 신예림 | 병합됨 (#88) |
| Audit Trail | 주요 업무 이벤트 append-only 기록·조회 | 신예림 | 병합됨 (#6·#43) |
| Command Center | 요약·상태 파이프라인·주의 3종·필터·최근 활동, 사무실 애니메이션, 하단 Room 현황 | 유수환 | 병합됨 (#121·#123·#126) |
| Ready & Schedule | 감사 대기 건 일정 배치·취소 (겹침 409) | 유수환 (테이블 신예림) | 병합됨 (API, 화면 #124) |
| 알림 | 일정 30분·10분 전 알림 엔진·독립 Runner, 화면 🔔 목록 | 최윤지 (엔진) · 유수환 (화면) | 병합됨 (#59·#84) · 에스컬레이션은 최윤지 확인 필요 |
| Front Room 문서 제시·결과 | 승인된 문서만 감사관에게 제시, 결과 기록(대응 중/Pass/Fail) | 신예림 (제시 API) · 유수환 (화면·결과 API) | 제시 병합됨 (#63·#68) · 결과 기록 (이 PR) |
| QA Head 감사 종료 | 미완료 확인 + 사유를 받고 종료 | 신예림 (API) · 유수환 (화면) | 병합됨 (화면 #125) |
| ZIP Export | 공개 승인된 증빙만 ZIP으로 다운로드 (요청마다 Release Gate 재검증, Action Item별 폴더·manifest) | 유수환 | 서버·화면 (이 PR, ZIP 구성 contracts §7-10 합의) |
| 검색 평가 | Gold Set v2 Dev30 E0 공통 기준선 ([ai/rag_gold_v2](ai/rag_gold_v2/README.md), [ADR-012](docs/architecture-decisions.md#adr-012-gold-set-v2-e0를-검색-평가-공통-기준선으로-사용)), 이후 구성 비교 | 최윤지·신예림 | E0 측정 완료, holdout 미평가 |

## 3. 업무 파이프라인 (제안 v0.2, 변경 가능)

> 이 12단계는 [ADR-007](docs/architecture-decisions.md#adr-007-업무-파이프라인-v02-12단계)에 **검토 중**으로 기록된 제안입니다. 기존 8단계 초안(v0.1)은 [ADR-002](docs/architecture-decisions.md#adr-002-초기-업무-흐름-v01)에 보존되어 있습니다.

| # | 단계 | 주 담당 |
|:---:|---|---|
| 1 | 합성 PDF/DOCX 문서 파싱 및 색인 | 최윤지 |
| 2 | Front Room에서 감사 요청 접수 | 유수환 |
| 3 | LLM Structured Outputs(기본 GPT-5.4-mini, ADR-016 검토 중)로 Action Item 추출 | 유수환 |
| 4 | 사용자 확인 후 Python 규칙 기반 부서 매핑 | 유수환 |
| 5 | ACL 기반 Hybrid RAG 검색 | 최윤지 |
| 6 | Back Room에서 증빙 선택·제출 및 Rule Engine 검증 | 신예림 |
| 7 | Error Ticket 관리 및 재검증 | 신예림 |
| 8 | QA Review 및 Release Gate | 신예림 |
| 9 | Ready & Schedule | 유수환 |
| 10 | Post-Audit | 유수환 |
| 11 | QA Head 감사 종료 | 유수환 (UI) |
| 12 | 공개 승인 증빙 ZIP Export | 유수환 |

## 4. 기술 스택 (v0.2, 변경 가능)

> 개발하면서 바뀔 수 있으며, 바뀌면 [ADR-001](docs/architecture-decisions.md#adr-001-기술-스택-v01--v02-갱신)에 기록합니다.

| 영역 | 기술 |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn/ui, React Router, TanStack Query |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL, pgvector |
| AI / RAG | GPT-5.4-mini(Action Item 추출 기본값, ADR-016 검토 중), PyMuPDF, python-docx, rank-bm25, BAAI/bge-m3, RRF, BAAI/bge-reranker-v2-m3 |
| Governance | Python Rule Engine, Context Checker, ACL, Release Gate, Audit Trail |
| Operations | APScheduler, Python zipfile, Docker Compose, pytest, GitHub Actions |
| Workflow (선택) | LangGraph — 도입 여부 TBD |

## 5. 팀원 및 역할

> 상세 소유권: [docs/ownership.md](docs/ownership.md)

| 팀원 | 역할 | 담당 |
|---|---|---|
| 유수환 | 기획·UX 리드 | 공통 화면·UX, Back Room 틀, Action Item 추출, 부서 매핑, ZIP Export, 도메인 데이터, 합성 데이터 최종 검수, E2E 시연 시나리오 |
| 최윤지 (`bblue6`) | AI 검색·평가·인프라 | 문서 파싱·색인, Hybrid RAG, 검색 평가, APScheduler, Docker Compose, GitHub Actions, GitHub 저장소 운영 |
| 신예림 | 데이터 신뢰·거버넌스 / DB 오너 | DB 스키마·Alembic, Rule Engine, Error Ticket, 상태 머신, QA 승인, Release Gate, ACL, 파일 열람, Audit Trail |

## 6. 저장소 구조와 소유권

> 폴더 안의 구조는 **담당자 자율**입니다. 여러 명이 함께 쓰는 폴더는 각자의 하위 경로를 [ownership.md §4](docs/ownership.md#4-폴더-담당)에 등록합니다.

```
auditflow-ai/
├── frontend/   # 공통 레이아웃·페이지: 유수환 / 검색 패널: 최윤지 / 증빙·검증·QA 패널: 신예림
├── backend/    # Action Item·부서 매핑·ZIP Export: 유수환 / 검색 API·스케줄러: 최윤지
│   │           # DB 모델·Alembic·Rule Engine·QA·Release Gate·ACL·Audit Trail: 신예림
│   └── dummy_data/  # 합성 문서 더미 109건 + 메타데이터 xlsx: 유수환 (최종 검수)
├── ai/         # 파싱, 청킹, 검색, 평가, AI 서비스 컨테이너: 최윤지
├── tests/      # E2E 시나리오: 유수환 / 차단·보안 테스트: 신예림 / 단위 테스트: 각 모듈 담당자
├── docs/       # 공통 문서 (변경 전 관련 담당자와 합의)
├── infra/      # Docker Compose 등: 최윤지
├── .github/    # PR 템플릿, GitHub Actions CI: 최윤지
├── CLAUDE.md   # Claude Code 공통 협업 규칙
└── .env.example
```

## 7. GitHub 협업 규칙

1. `main`에 직접 Push하지 않습니다.
2. `main`에서 분기한 feature 브랜치에서 작업합니다. 예) `feature/rule-engine-evidence-check`
3. Pull Request로 `main`에 병합하며, **PR 작성자가 테스트 결과를 확인한 뒤 직접** 병합합니다. 리뷰어 지정과 리뷰 승인은 필요하지 않습니다.
4. PR 전에 로컬 테스트를 실행하고 결과를 그대로 적습니다.
5. 다른 담당자의 모듈을 무단으로 수정하지 않습니다. ([담당 영역](docs/ownership.md#10-다른-담당자의-모듈을-수정해야-할-때))
6. 담당 영역 안의 구현은 담당자 자율입니다. 다른 담당자와 연결되는 지점([contracts.md](docs/contracts.md))을 바꿀 때만 관련 담당자와 먼저 합의합니다. **DB 마이그레이션은 신예림이 관리**합니다.
7. API 키·비밀번호 등 비밀정보는 커밋하지 않습니다. 필요한 변수는 `.env.example`에 이름과 설명만 추가합니다.
8. 설계가 바뀌면 [docs/architecture-decisions.md](docs/architecture-decisions.md)와 관련 문서를 함께 갱신합니다.
9. main 히스토리 변경과 force push는 금지합니다.

자세한 규칙은 [CLAUDE.md](CLAUDE.md)를 참고하세요.

## 8. 실행 방법

> 로컬 개발용입니다 (운영 배포 구성 아님). 상세: [infra/README.md](infra/README.md), 화면: [frontend/README.md](frontend/README.md)

```bash
# 1) DB · backend · frontend 한 번에 (infra/.env는 infra/.env.example을 복사해 채움, 커밋 금지)
docker compose -f infra/docker-compose.yml --env-file infra/.env up --build -d

# 2) 시드 (처음 한 번, 순서대로)
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate python -m scripts.seed_documents --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --files dummy_data
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate python -m scripts.seed_people
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate python -m scripts.seed_demo_session

# 3) (검색 모델·색인이 없는 PC) 시연 준비 — A-01은 감사 대기+공개 승인, A-02는 책임자 검토 대기까지 미리 진행, A-03은 배정만 (Top 5 시연용)
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate python -m scripts.seed_demo_progress --files dummy_data
```

> 시연 준비 스크립트는 검색·증빙 후보 구간만 화면 대신 **같은 서버 함수**(증빙 선택·제출·Rule Engine·책임자 검토·공개 승인)로 진행합니다. 이후 일정·제시·결과·종료·ZIP은 화면으로 진행한 것과 똑같이 동작합니다. 검색 기록은 남지 않고, 증빙은 '직접 첨부'로 표시됩니다. A-03(Deviation·CAPA)은 검색이 있는 환경에서 관련 문서 Top 5 확인·선택을 직접 보여 주기 위한 건입니다 ([e2e-demo-scenario.md 장면 2-A](docs/e2e-demo-scenario.md)).

- 화면: http://localhost:5173 (compose로 띄우면 실제 API가 기본, 2026-11-12) · MOCK으로 보기: http://localhost:5173/?api=mock
- API 문서: http://localhost:8000/docs

### 테스트

| 대상 | 명령 | CI |
|---|---|---|
| Backend | `python -m pytest tests/backend -q` (테스트 DB 필요) | ✅ python-backend |
| AI | `python -m pytest ai/tests -q` | ✅ python-ai |
| Frontend 타입·빌드 | `cd frontend && npm run typecheck && npm run build` | ✅ frontend |
| Frontend 단위 테스트 | `cd frontend && npm test` (vitest) | ❌ CI에 없음 → PR 병합 전 로컬 실행 |
| 비밀정보 검사 | gitleaks | ✅ secret-scan |

## 9. 진행 상황

| 날짜 | 내용 |
|---|---|
| 2026-11-04 | 저장소 초기 구성 (폴더 구조, 협업 규칙, PR 템플릿, 설계 결정 기록) — PR #1 |
| 2026-11-04 | 공통 협업 계약 초안 (역할 분담, 소유권, API·DB 계약, 용어집, ADR-006·007) |
| 2026-11-05 ~ 11-09 | 합성 문서 109건, DB·Alembic, Action Item 추출·배정, 검색, 증빙·Rule Engine·Error Ticket·QA·Release Gate, Audit Trail, 알림 엔진, Docker Compose·CI 병합 (PR별 내용은 [§2](#2-주요-기능-구현-현황)) |
| 2026-11-10 | Ready & Schedule 화면 API 연결 (#124), 감사 종료 화면 (#125), 하단 Room 현황 실제 데이터 (#126), 사무실 애니메이션 (#123). ZIP Export는 합의 대기 |
