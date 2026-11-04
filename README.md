# AuditFlow AI

> **ONE REQUEST, ONE TRACE**

AI-powered medical device audit response platform with evidence-grounded RAG, action tracking, and QA approval workflows.

| | |
|---|---|
| 팀명 | 감사합니다 |
| 프로젝트명 | AuditFlow AI |
| 저장소 | https://github.com/auditflow-team/auditflow-ai |
| 현재 단계 | **초기 설계 (v0.1)** — 기능 구현 전 |

> 📌 이 README는 개발이 진행되면서 계속 바뀝니다. 기술 스택과 업무 흐름은 확정된 것이 아니라 **초기 설계안**이며, 바뀐 내용과 이유는 [docs/architecture-decisions.md](docs/architecture-decisions.md)에 기록합니다.

---

## 1. 프로젝트 목적

의료기기 감사 대응에서는 하나의 감사 요청이 여러 Action Item으로 나뉘고, 여러 부서와 증빙 문서, 검토 절차를 거칩니다. 이 과정에서 근거가 불분명한 응답이나 승인되지 않은 문서의 외부 제출, 누가 언제 무엇을 했는지 알 수 없는 문제가 생기기 쉽습니다.

AuditFlow AI는 **하나의 감사 요청을 처음부터 사후조치까지 하나의 추적 경로로 관리**하는 것을 목표로 합니다.

### 신뢰성 목표 (설계가 바뀌어도 유지)

- **증빙 근거 확인** — 응답은 확인 가능한 증빙에 근거해야 하며, 근거 위치를 추적할 수 있어야 합니다.
- **미승인 문서 외부 공개 방지** — QA 승인을 거치지 않은 문서는 외부로 나가지 않습니다.
- **중요 작업 이력 추적** — 배정, 수정, 검증, 승인, 응답 등 중요한 작업은 이력을 남깁니다.

## 2. 주요 기능 (계획)

> 아래 기능은 모두 **구현 전** 계획입니다. 구현되면 상태를 갱신합니다.

| 기능 | 설명 | 상태 |
|---|---|---|
| 감사 요청 관리 | 감사 요청 등록과 요청 단위 추적 | 계획 |
| Action Item 추출 | 요청 원문에서 처리할 항목을 구조화 | 계획 |
| 담당 부서 배정 | Action Item별 담당 부서·담당자 지정 | 계획 |
| 증빙 검색 (RAG) | 사내 문서에서 관련 증빙 후보 검색 | 계획 |
| 오류 검증 | 응답·증빙의 누락·불일치를 규칙 기반으로 검증 | 계획 |
| QA 검토·승인 | 권한 있는 담당자의 검토와 승인/반려 | 계획 |
| Audit Trail | 중요 작업 이력 기록과 조회 | 계획 |

## 3. 초기 업무 흐름 (변경 가능)

> 팀 합의에 따라 단계가 추가·통합·변경될 수 있습니다.

```
① 감사 요청 접수 → ② Action Item 추출 → ③ 담당 부서 배정 → ④ 증빙 검색
→ ⑤ 오류 검증·협업 → ⑥ QA 검토·승인 → ⑦ 감사관 응답 → ⑧ 사후조치
```

| 단계 | 이름 | 하는 일 (초안) |
|:---:|---|---|
| 1 | 감사 요청 접수 | 감사 요청을 등록하고 추적 단위를 생성 |
| 2 | Action Item 추출 | 요청을 처리 가능한 항목 단위로 구조화 |
| 3 | 담당 부서 배정 | 항목별 담당 부서·담당자 지정 |
| 4 | 증빙 검색 | 항목과 관련된 사내 문서·증빙 후보 검색 |
| 5 | 오류 검증·협업 | 증빙과 응답 초안의 오류를 검증하고 담당자 간 보완 |
| 6 | QA 검토·승인 | QA 담당자가 검토 후 승인 또는 반려 |
| 7 | 감사관 응답 | 승인된 응답만 감사관에게 제출 |
| 8 | 사후조치 | 감사 결과에 따른 후속 조치 관리 |

## 4. 현재 검토 중인 기술 스택

> 확정된 스택이 아닙니다. 개발하면서 바뀔 수 있으며, 바뀌면 [docs/architecture-decisions.md](docs/architecture-decisions.md)에 기록합니다.

| 영역 | 검토 중인 기술 |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn/ui |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL, pgvector |
| AI / RAG | GPT-4o-mini, BM25, BGE-M3, RRF, BGE Reranker, Contextual Retrieval |
| Workflow | LangGraph |
| Validation | Python Rule Engine |
| DevOps | Docker Compose, GitHub Actions |

## 5. 팀원 및 역할

> 역할은 진행 상황에 따라 조정될 수 있습니다. 팀원 이름·GitHub 계정은 역할 확정 후 기재합니다.

| 팀원 | 담당 |
|---|---|
| TBD | GitHub 관리자 · Rule Engine · 권한 · Audit Trail |
| TBD | TBD |
| TBD | TBD |

## 6. 저장소 구조

```
auditflow-ai/
├── frontend/   # 사용자 화면
├── backend/    # API, 워크플로우, 권한, Audit Trail, Rule Engine
├── ai/         # LLM 연동, 검색(RAG)
├── tests/      # 여러 영역에 걸친 통합/E2E 테스트
├── docs/       # 설계 결정 기록, API 명세, DB 스키마
├── infra/      # Docker Compose, 배포, CI 관련 설정
├── .github/    # PR 템플릿, (예정) GitHub Actions
├── CLAUDE.md   # Claude Code 공통 협업 규칙
└── .env.example
```

> 폴더 구성도 설계에 따라 바뀔 수 있습니다.

## 7. GitHub 협업 규칙

1. `main`에 직접 Push하지 않습니다.
2. `main`에서 분기한 feature 브랜치에서 작업합니다. 예) `feature/rule-engine-evidence-check`
3. Pull Request로 `main`에 병합하며, **GitHub 관리자 확인 후** 병합합니다.
4. PR 전에 로컬 테스트를 실행하고 결과를 그대로 적습니다.
5. API·DB 스키마 변경은 관련 팀원과 먼저 협의합니다.
6. API 키·비밀번호 등 비밀정보는 커밋하지 않습니다. 필요한 변수는 `.env.example`에 이름과 설명만 추가합니다.
7. 설계가 바뀌면 [docs/architecture-decisions.md](docs/architecture-decisions.md)와 관련 문서를 함께 갱신합니다.

자세한 규칙은 [CLAUDE.md](CLAUDE.md)를 참고하세요.

## 8. 실행 방법

아직 실행 가능한 코드가 없습니다. 구현이 진행되면 설치 및 실행 방법을 추가합니다.

## 9. 진행 상황

| 날짜 | 내용 |
|---|---|
| 2026-11-04 | 저장소 초기 구성 (폴더 구조, 협업 규칙, PR 템플릿, 설계 결정 기록) |
