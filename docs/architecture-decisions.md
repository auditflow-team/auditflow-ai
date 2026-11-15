# 설계 결정 기록 (Architecture Decisions)

AuditFlow AI의 기술 선택, 아키텍처, 업무 흐름에 대한 결정과 그 이유를 기록합니다.
설계가 바뀌면 기존 기록을 지우지 말고 **새 항목을 추가**한 뒤, 이전 항목의 상태를 `대체됨`으로 바꿉니다.

## 상태 정의

| 상태 | 의미 |
|---|---|
| 검토 중 | 초기 설계안. 구현하면서 검증 중이며 바뀔 수 있음 |
| 채택 | 팀이 합의했고 현재 기준으로 사용 |
| 대체됨 | 이후 결정으로 바뀜 (어떤 항목으로 바뀌었는지 표시) |
| 철회 | 채택하지 않기로 함 |

[contracts.md](contracts.md) 등 다른 문서의 표기와는 다음처럼 대응합니다: **채택 = CONFIRMED**, **검토 중 = PROPOSED**, 미결정 항목 = **TBD**.

## 목록

| ID | 제목 | 상태 | 날짜 |
|---|---|---|---|
| ADR-001 | 기술 스택 (v0.1 → v0.2 갱신) | 검토 중 | 2026-11-04 |
| ADR-002 | 초기 업무 흐름 (v0.1) | 검토 중 (ADR-007 제안으로 대체 검토 중) | 2026-11-04 |
| ADR-003 | 신뢰성 목표 | 채택 | 2026-11-04 |
| ADR-004 | LLM 역할 범위와 규칙 기반 검증 | 검토 중 | 2026-11-04 |
| ADR-005 | main 브랜치 보호 방식 | 검토 중 | 2026-11-04 |
| ADR-006 | Release Gate를 외부 공개의 단일 차단 지점으로 사용 | 원칙 채택 / 세부 검토 중 | 2026-11-04 |
| ADR-007 | 업무 파이프라인 v0.2 (12단계) | 검토 중 | 2026-11-04 |
| ADR-008 | Frontend 기본 구조와 공용 경로 | 검토 중 | 2026-11-04 |
| ADR-009 | 합성 문서 더미 v1 (109건)과 저장 위치 | 검토 중 | 2026-11-05 |
| ADR-010 | Backend 공통 API 앱 구조와 담당자별 라우터 | 검토 중 | 2026-11-05 |
| ADR-011 | MVP 개발 범위 — 인증·권한 관리 고도화 제외, 핵심 업무 흐름 유지 | 채택 | 2026-11-06 (채택 2026-11-10) |
| ADR-012 | Gold Set v2 E0를 검색 평가 공통 기준선으로 사용 | 채택 | 2026-11-09 |
| ADR-013 | 본문 근거 질문 확장 세트 Gold Content v1 (Gold v2·E0 동결 유지) | 검토 중 | 2026-11-11 |
| ADR-014 | 사내 문서 열람 ACL 삭제 — 외부 공개는 Release Gate만 | 채택 | 2026-11-12 |
| ADR-015 | Front Room 문서 제시는 QA 공개 승인 없이 감사 대기 문서로 | 대체됨 (→ ADR-020) | 2026-11-12 |
| ADR-016 | Action Item 추출 기본 모델 GPT-5.4-mini 전환 (v2.1.1) | 검토 중 | 2026-11-13 |
| ADR-017 | Action Item 추출 v3 · request_text v3 (공유 문장만 LLM 분리) | 검토 중 | 2026-11-14 |
| ADR-018 | QA 검토 단계 · 담당자 PDF 업로드 · 부서 혼합 허용 | 채택 | 2026-11-13 |
| ADR-019 | Front Room 감사 완료 · Fail 구분(Major/Minor) · Post-Audit 결과 지정 | 채택 | 2026-11-14 |
| ADR-020 | Front Room 문서 제시도 QA 공개 승인 뒤 (ADR-015 대체) · QA Fail은 공유 문서의 다른 건 승인을 풀지 않음 | 채택 | 2026-11-14 |
| ADR-B1 (백업 브랜치 초안) | 문서별 소제목·근거 요약 (Qwen / GPT-5.4-mini 백엔드 교체형) — `backup/gpt-document-focus` 전용, main 미병합 | 검토 중 | 2026-11-14 |

---

## ADR-001. 기술 스택 (v0.1 → v0.2 갱신)

- **상태**: 검토 중
- **날짜**: 2026-11-04 (v0.1 작성, 같은 날 v0.2 갱신)

### 내용 (v0.2 — 현재 기준)
| 영역 | 기술 |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn/ui, React Router, TanStack Query |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL, pgvector |
| AI / RAG | GPT-5.4-mini(Action Item 추출 기본값 — ADR-016 검토 중, 이전 GPT-4o-mini), PyMuPDF, python-docx, rank-bm25, BAAI/bge-m3, RRF, BAAI/bge-reranker-v2-m3 |
| Governance | Python Rule Engine, Context Checker, ACL, Release Gate, Audit Trail |
| Operations | APScheduler, Python zipfile, Docker Compose, pytest, GitHub Actions |
| Workflow (선택) | LangGraph — 도입 여부 TBD |

### v0.1 → v0.2 변경 사항
| 변경 | 내용 |
|---|---|
| 추가 | React Router, TanStack Query, PyMuPDF, python-docx, rank-bm25, APScheduler, Python zipfile, pytest |
| 구체화 | BM25 → `rank-bm25`, BGE-M3 → `BAAI/bge-m3`, BGE Reranker → `BAAI/bge-reranker-v2-m3` |
| 분류 변경 | Validation(Python Rule Engine) → Governance 영역으로 확장 (Context Checker, ACL, Release Gate, Audit Trail) |
| 위상 변경 | LangGraph: 필수 Workflow 기술 → **선택 사항** (도입 여부 TBD) |
| 표기 변경 | Contextual Retrieval은 기술이 아니라 기법이므로 표에서 빼고, [glossary.md](glossary.md)에서 정의 |

### 내용 (v0.1 — 기록 보존)
| 영역 | 검토 중인 기술 |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn/ui |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL, pgvector |
| AI / RAG | GPT-4o-mini, BM25, BGE-M3, RRF, BGE Reranker, Contextual Retrieval |
| Workflow | LangGraph |
| Validation | Python Rule Engine |
| DevOps | Docker Compose, GitHub Actions |

### 배경
개발 초기 단계라 구현하면서 검증이 필요합니다. 특히 아래 항목은 실제 구현과 측정 후에 유지할지 판단합니다.

### Scheduler 실행 배치 (2026-11-09, 프로젝트 담당자 승인)
기존 backend 이미지를 재사용하는 별도 Compose 서비스에서
기존 DB Runner CLI를 실행합니다. migration 성공 후 시작하고 FastAPI 수명주기·worker 수와 분리합니다.
앱 DB 설정만 공유하고 검색 캐시·RAG 설정은 연결하지 않습니다. 핵심 알림/잠금 로직과 DB 스키마는 유지합니다.
실행·종료·격리 검증은 [infra/README.md](../infra/README.md#scheduler-자동-실행)에 기록합니다.

### 검증이 필요한 항목
- 검색 구성(BM25 + BGE-M3 + RRF + BGE Reranker)을 모두 쓸 필요가 있는지: 측정 후 판단 (E0/E1/E2 평가)
- LangGraph 도입이 업무 흐름 관리에 실제로 필요한지
- 로컬 임베딩·리랭커 모델의 실행 환경(CPU/GPU, 메모리)
- APScheduler 작업 저장소 방식 (메모리 / DB) — v0.2에서 추가

> 성능 비교 결과를 기록할 때는 실제로 측정한 값과 측정 조건만 적습니다.

---

## ADR-002. 초기 업무 흐름 (v0.1)

- **상태**: 검토 중
- **날짜**: 2026-11-04

### 내용
```
감사 요청 접수 → Action Item 추출 → 담당 부서 배정 → 증빙 검색
→ 오류 검증·협업 → QA 검토·승인 → 감사관 응답 → 사후조치
```

### 배경
의료기기 감사 대응의 일반적인 처리 순서를 바탕으로 한 초안입니다. 단계의 통합·분리·순서는 구현과 팀 논의에 따라 바뀔 수 있습니다.

### 열린 질문
- "오류 검증·협업" 단계에서 반려가 나오면 어느 단계로 돌아가는지
- "사후조치"를 이번 프로젝트 범위에 넣을지

> 2026-11-04: 이 8단계를 구체화한 12단계 파이프라인이 [ADR-007](#adr-007-업무-파이프라인-v02-12단계)로 제안되었습니다. 팀이 ADR-007을 채택하면 이 항목의 상태를 `대체됨 (→ ADR-007)`으로 바꿉니다.

---

## ADR-003. 신뢰성 목표

- **상태**: 채택
- **날짜**: 2026-11-04

### 내용
기술 스택이나 업무 흐름이 바뀌어도 아래 목표는 유지합니다.

1. **증빙 근거 확인** — 응답이 어떤 증빙의 어느 부분에 근거하는지 추적할 수 있어야 한다.
2. **미승인 문서 외부 공개 방지** — QA 승인 전 문서는 외부 제출·다운로드·공유 경로로 나가지 않는다.
3. **중요 작업 이력 추적** — 배정, 수정, 검증, 승인, 응답 등 중요한 작업은 누가, 언제, 무엇을 했는지 남긴다.

### 배경
감사 대응에서는 근거가 없거나 승인되지 않은 응답, 이력이 남지 않는 처리 과정이 실제 위험이 됩니다. 이 프로젝트의 슬로건(ONE REQUEST, ONE TRACE)이 뜻하는 핵심 가치이기도 합니다.

---

## ADR-004. LLM 역할 범위와 규칙 기반 검증

- **상태**: 검토 중
- **날짜**: 2026-11-04

### 내용 (초기 방향)
- 생성형 LLM은 주로 **Action Item 구조화**와 **Contextual Retrieval**에 사용한다.
- 오류 검증과 증빙 적격성 판단은 결정론적인 **Python Rule Engine**이 수행한다.
- **검색 관련성**(문서가 질의와 얼마나 관련 있는가)과 **증빙 적격성**(감사 증빙으로 제출 가능한가)을 구분한다. 관련성이 높다는 이유만으로 증빙으로 채택하지 않는다.

### 배경
검증 결과를 재현하고 설명할 수 있어야 ADR-003의 목표를 지킬 수 있습니다. LLM의 사용 범위를 넓히려면 이 기록에 새 결정을 추가합니다.

### 보강 (2026-11-04)
상태는 **검토 중**으로 유지하며, 프로젝트 개요에서 정한 제약에 맞춰 표현을 구체화합니다.
- LLM 사용 범위: **Action Item 추출**(GPT-4o-mini Structured Outputs)과 **색인용 Contextual 문맥 생성**
- LLM이 규제 적합성, 공개 승인, QA 판단을 **직접 결정하지 않는다.**
- 부서 매핑도 LLM이 아닌 Python 규칙으로 결정한다.
- 용어 정의: [glossary.md](glossary.md) / 인터페이스: [contracts.md §5-A, §5-B](contracts.md#5-모듈-간-인터페이스)

### 확장 제안 (2026-11-11, 2026-11-13 수정) — PROPOSED, 팀 최종 확인 전
- **내용:** 내부 직원 검색에 한해 LLM 사용을 두 가지 넓힌다. ① 질문 라우팅(Jev `jev-1.14.0`, 출력 형태만 `DOCUMENT_SEARCH`/`EVIDENCE_ANSWER`로 분류, 실패 시 `DOCUMENT_SEARCH`. 외부로는 질문만) ② 근거 기반 사실 답변(**로컬 모델 Qwen3-8B 예정**, 검색 Top 5 ∩ ACL ∩ Scope 문서 원문만 근거, 주장별 문서·페이지·원문 인용, 서버가 인용 원문·수치·부정 극성·글자 겹침을 검증 — 마지막 둘은 휴리스틱이며 반의어 치환은 못 잡음, 실패·근거 없음은 `NO_EVIDENCE`, 로컬 생성기 미설정은 `UNAVAILABLE`). 외부 모델에 보낼 수 있는 것은 감사 요청문(→ 외부 GPT, Action Item 추출)과 직원 검색 질문(→ 외부 Jev, 라우팅) 두 가지뿐이며, 실제·합성 문서의 본문·청크·검색 근거·인용 구절(문서 제목 포함 문서 정보)은 보내지 않는다. 색인용 Contextual 문맥 생성은 도입할 때 로컬 모델만 쓴다. 금지 범위는 [contracts §0-3](contracts.md#0-업무-요구사항과-안전-규칙)과 같다. API는 [contracts §5-J](contracts.md#j-검색-질문-라우팅--근거-기반-참고-답변--proposed) `POST /api/v1/search/answer`(기존 `/api/v1/search`는 변경 없음). X9 LLM 재정렬은 운영 범위 밖의 별도 실험 과제로 두며, 도입하더라도 로컬 모델로 검색 결과 순서만 바꾸고 적격성·QA·Release·공개 승인에는 관여하지 않는다.
- **배경:** R1 실험(2026-11-11, `ai/rag_routing/README.md`). Dev38: J0 37/38, 교차 표현 v1 26문항(스트레스 테스트, 독립 블라인드 아님): J0 26/26, GPT-4o-mini 24/26, 규칙 20/26. J0·GPT-4o-mini 차이는 유의하지 않음(McNemar p = 0.5). Holdout22 라우팅 평가는 미실행.
- **영향:** 확정 전까지 `EVIDENCE_ANSWER_ENABLED`·`EXTERNAL_LLM_TRANSFER`·`VITE_EVIDENCE_ANSWER` 기본값으로 비활성. `EXTERNAL_LLM_TRANSFER`는 질문 라우터에만 적용. Audit Trail은 contracts §6.1 `EVIDENCE_ANSWER_GENERATED`(2026-11-12 #155 병합)를 따른다. **변경 (2026-11-13, 신예림·유수환 피드백):** 처음 제안한 외부 GPT-4o-mini 답변 생성과 `synthetic_only`일 때의 발췌 전송은 철회하고 로컬 모델 전용으로 바꾼다(PR #154에서 외부 답변 생성기 코드 제거). 검토한 대안: 기존 `/search` 응답에 필드 추가 → §5-A CONFIRMED 계약 변경이라 택하지 않음.
- **로컬 모델 연결 (2026-11-13, 최윤지, 초안):** 근거 답변 백엔드는 Ollama Native `POST /api/chat`의 `qwen3:8b`만 쓴다(`ai/rag_service/local_backend.py`, `stream:false`·`think:false`·`num_ctx 8192`·`num_predict 512`·`temperature 0`·JSON Schema 출력, 타임아웃 기본 120초 — 미측정 시작값). 새 Python 의존성 없음(표준 라이브러리 `http.client`). 연결 조건: 허용 호스트 `127.0.0.1`·`localhost`·`::1`·`host.docker.internal`, 해석된 모든 주소와 실제 연결 상대 주소가 loopback(앞 셋) 또는 loopback·RFC 1918·IPv6 ULA 주소(`host.docker.internal`, link-local·공인·문서용 대역 제외)일 것, 이름 해석은 요청마다 다시 함, 프록시 환경변수 무시, 리다이렉트 미추종, 호출마다 `/api/tags`로 로컬 gguf 모델·원격(클라우드) 표시 없음 확인. 하나라도 실패하면 연결·호출하지 않고 `UNAVAILABLE`. Docker 백엔드는 `http://host.docker.internal:11434`(Docker Desktop이 호스트 loopback으로 전달, Ollama는 127.0.0.1에만 바인드). Audit의 `answer_model`은 `qwen3:8b@sha256:<Ollama manifest digest>` — **가중치(GGUF) 파일 해시가 아님**, 확인 못 하면 `qwen3:8b`만. 남은 위험: `host.docker.internal`이 사설 주소로 해석된다는 것은 같은 기계라는 증명이 아님(Docker 이름 해석에 의존). 적용 범위: `POST /api/v1/search/answer`와 Action Item 자동 검색 `POST /api/v1/action-items/{id}/auto-search`(contracts §5-K, PR #161) 모두 `get_answer_service` → `AnswerService`를 거치므로 **같은 로컬 답변 생성기**를 쓴다. 자동 검색의 질문은 저장된 `request_text`이며, 문서 발췌는 이 경로에서도 로컬 모델로만 간다. `EVIDENCE_ANSWER_GENERATED` 기록은 두 경로 모두 `AnswerService`가 요청당 1건 남긴다(변경 없음).

---

## ADR-005. main 브랜치 보호 방식

- **상태**: 검토 중
- **날짜**: 2026-11-04

### 내용
- 현재 저장소는 Private이고 조직은 무료 플랜이라 GitHub 브랜치 보호와 Ruleset을 쓸 수 없습니다. (API가 403을 반환함)
- 당분간은 **협업 규칙(CLAUDE.md)과 GitHub 관리자 확인**으로 main 직접 Push 금지를 지킵니다.

### 대안
- 조직을 GitHub Team으로 업그레이드 (유료, Private 유지)
- 저장소를 Public으로 전환 (감사 도메인 특성상 권장하지 않음)
- main으로의 push를 막는 로컬 pre-push hook 도입

### 보강 (2026-11-04)
- GitHub 저장소 관리 담당: **최윤지 (`bblue6`)** — [ownership.md §9](ownership.md#9-github-저장소-관리--confirmed)
- Private 무료 플랜을 유지하기로 했으므로, 협업 규칙으로 운영하는 방식을 계속 사용합니다.

### 변경 (2026-11-05)
- 관리자 확인 후 병합하던 방식을 바꿔, **PR 작성자가 테스트 결과를 확인한 뒤 직접 병합**합니다. 위 "GitHub 관리자 확인"은 더 이상 적용하지 않습니다.
- PR에 리뷰어를 지정하거나 리뷰를 요청하지 않으며, 리뷰 승인은 병합 조건이 아닙니다.
- 다른 담당자의 영역이나 공통 계약을 바꾸는 경우에는 리뷰 대신 PR을 만들기 전에 해당 담당자와 합의합니다 (CLAUDE.md 규칙 6·7·13).
- 이유: 관리자 한 명이나 리뷰어가 모든 PR을 확인하면 병목이 생기고, 각자 담당 영역 안의 구현은 담당자 자율이기 때문입니다.
- 확인 (2026-11-05): 브랜치 보호·Ruleset API는 여전히 403(무료 Private 플랜)이라, GitHub 쪽에 필수 리뷰 승인 설정은 없습니다.

---

## ADR-006. Release Gate를 외부 공개의 단일 차단 지점으로 사용

- **상태**: 원칙 채택 / 세부 검토 중
- **날짜**: 2026-11-04

### 내용
**채택 (CONFIRMED)**
- 문서가 외부로 나가는 모든 경로(ZIP Export 등)는 **Release Gate**를 거친다.
- 공개 승인은 문서 ID·버전·해시 단위로 확인하며, ACL도 함께 검사한다.
- ZIP Export는 **다운로드 직전에 Release Gate를 다시 실행**하고, 승인되지 않은 문서는 ZIP에 넣지 않는다.
- ZIP Export는 Release Gate 로직을 직접 다시 구현하지 않고 Release Gate 모듈을 호출한다.
- `AUDIT_READY`와 `APPROVED_FOR_RELEASE`는 다른 상태이며, QA 공개 승인과 QA Head 감사 종료는 별개다.

**검토 중 (PROPOSED)** — 상세는 [contracts.md §5-C, §7](contracts.md#7-release-gate--zip-export-연동-조건)
- Release Gate 입력·출력 데이터와 제외 사유 코드

**확정 (2026-11-10 유수환·신예림 합의, contracts §7-5·9·10)**
- export 시점의 파일 해시 확인은 Release Gate가 하고, ZIP은 확인된 바이트만 씀
- 승인된 문서가 없으면 409 `NOTHING_TO_EXPORT`
- ZIP 내부 구성: README.txt + manifest.csv + 제출된 Action Item별 폴더 + `기타/`

**미결정 (TBD)**
- 승인 무효화 전에 이미 내려받은 ZIP의 처리

**담당자 자율**
- Release Gate 판정 구현(신예림), ZIP 생성 구현과 SIMULATION 표시 방법(유수환)

### 배경
ADR-003의 "미승인 문서 외부 공개 방지"를 코드 수준에서 보장하려면, 공개 판단이 한 곳에서만 이루어져야 합니다. ZIP Export(유수환)와 Release Gate(신예림)는 담당자가 다르므로, 판단 로직이 중복되거나 어긋나지 않도록 단일 모듈로 둡니다. 판정을 캐시하면 승인이 무효화된 뒤에도 문서가 나갈 수 있으므로, 매번 다시 실행합니다.

### 영향
- 유수환: ZIP Export가 다운로드 요청마다 Release Gate 인터페이스를 호출해야 합니다.
- 신예림: Release Gate, ReleaseApproval 모델, 승인 무효화 API를 제공합니다.
- 테스트: 미승인, 무효화, 해시 불일치, ACL 거부 문서가 ZIP에 들어가지 않는지 확인하는 차단 테스트를 신예림이 맡습니다.

---

## ADR-007. 업무 파이프라인 v0.2 (12단계)

- **상태**: 검토 중
- **날짜**: 2026-11-04
- **관계**: ADR-002(8단계 v0.1)를 구체화한 안입니다. 채택하면 ADR-002를 대체합니다.

### 내용
| # | 단계 | 주 담당 |
|:---:|---|---|
| 1 | 합성 PDF/DOCX 문서 파싱 및 색인 | 최윤지 |
| 2 | Front Room에서 감사 요청 접수 | 유수환 |
| 3 | GPT-4o-mini Structured Outputs로 Action Item 추출 | 유수환 |
| 4 | 사용자 확인 후 Python 규칙 기반 부서 매핑 | 유수환 |
| 5 | ACL 기반 Hybrid RAG 검색 | 최윤지 (ACL: 신예림) |
| 6 | Back Room에서 증빙 선택·제출 및 Rule Engine 검증 | 신예림 (Back Room 틀: 유수환) |
| 7 | Error Ticket 관리 및 재검증 | 신예림 |
| 8 | QA Review 및 Release Gate | 신예림 |
| 9 | Ready & Schedule | 유수환 (알림: 최윤지) |
| 10 | Post-Audit | 유수환 |
| 11 | QA Head 감사 종료 | UI 유수환 / API 신예림 (PROPOSED) |
| 12 | 공개 승인 증빙 ZIP Export | 유수환 (Release Gate: 신예림) |

### ADR-002와의 대응
| ADR-002 (v0.1) | ADR-007 (v0.2) |
|---|---|
| — | 1 문서 파싱 및 색인 (신규) |
| 감사 요청 접수 | 2 |
| Action Item 추출 | 3 |
| 담당 부서 배정 | 4 |
| 증빙 검색 | 5 |
| 오류 검증·협업 | 6, 7 |
| QA 검토·승인 | 8 |
| 감사관 응답 | 9 (Ready & Schedule)에 해당하는지 확인 필요 |
| 사후조치 | 10 Post-Audit |
| — | 11 QA Head 종료, 12 ZIP Export (신규) |

### 열린 질문
- ADR-002의 "감사관 응답"이 9단계 Ready & Schedule에 해당하는지
- 11단계에서 미완료 요청이 있을 때 종료를 허용할지 (TBD)

---

## ADR-008. Frontend 기본 구조와 공용 경로

- **상태**: 검토 중
- **날짜**: 2026-11-04
- **관련 PR**: #

### 내용
- `frontend/`를 Vite + React + TypeScript 앱 하나로 구성합니다 (ADR-001 스택 범위 안).
- `frontend/src/shared/`를 공용 경로로 둡니다: contracts.md를 옮긴 타입(`contracts.ts`), `/api/v1` 클라이언트, shadcn/ui 컴포넌트.
- 기능 코드는 `frontend/src/features/<기능>/`에 담당자별로 둡니다. 경로 등록은 [ownership.md §4](ownership.md#4-폴더-담당).
- Back Room은 유수환의 틀(`BackRoomFrame`)이 슬롯을 제공하고, 검색 패널(최윤지)·증빙 패널(신예림)을 끼우는 방식입니다. 패널 데이터 전달은 React Context 초안입니다 (contracts §5-E, 전달 방식 PROPOSED).
- Vite 환경변수는 저장소 루트 `.env`를 읽습니다 (`envDir: ".."`). 새 변수는 추가하지 않았습니다.
- shadcn/ui가 쓰는 보조 라이브러리(`clsx`, `tailwind-merge`, `class-variance-authority`, `lucide-react`)를 함께 설치합니다.

### 배경
세 명이 같은 `frontend/`에 패널을 붙이므로, 공용 기반과 담당 경로를 먼저 나눠야 충돌 없이 병렬 작업할 수 있습니다.
대안으로 패널별 별도 앱(마이크로 프론트엔드)을 검토했으나 현재 규모에 과도하다고 보고 제외했습니다 (CLAUDE.md §11).

### 영향
- 최윤지·신예림은 패널 작업 시 자기 경로(예: `features/search/`, `features/evidence/`)를 ownership.md §4에 등록합니다.
- `shared/contracts.ts`는 contracts.md와 함께 바뀌어야 합니다.

---

## ADR-009. 합성 문서 더미 v1 (109건)과 저장 위치

- **상태**: 검토 중
- **날짜**: 2026-11-05
- **관련 PR**: #8

### 내용
- 합성 문서 109건(PDF)과 메타데이터 xlsx를 `backend/dummy_data/`에 둡니다. 메타데이터의 정본은 xlsx입니다.
- 시연 감사는 `AUD-2026-01` 하루 감사 1회이고, 메인 시나리오는 원자재 변경 CHG-2507의 Validation · Stability · Deviation 확인입니다. 기준 범위는 제품 P-01 · Lot L-2507 · 변경 CHG-2507입니다.
- 함정 문서 23건에 의도된 오류(구버전, 미승인, 제품·Lot·변경번호 불일치, 공개 제한, 첨부 누락)를 심고, 규칙 검증 기대값을 `FAIL`로 둡니다.
- xlsx의 정답셋 구분 · 규칙 검증 기대값 · 의도된 오류 유형은 **평가용 정답**이며, 색인이나 Rule Engine 입력으로 쓰지 않습니다.
- 상세: [backend/dummy_data/README.md](../backend/dummy_data/README.md)

### 배경
- 검색, Rule Engine, Release Gate가 각각 무엇을 걸러내는지 보이려면, 기준 범위와 비슷하지만 증빙으로 쓰면 안 되는 문서가 함께 있어야 합니다.
- `.gitignore`가 최상위 `/data/`를 무시하므로 커밋할 수 있는 다른 경로가 필요했습니다. 문서가 먼저 업로드되어 현재 경로를 기록하며, 최종 위치(예: 최상위 `samples/`)는 팀 합의 대상입니다.

### 영향
- 최윤지: 파싱·색인 입력이 PDF 109건입니다 (DOCX 없음). Gold Set 초안의 관련성 라벨 검토, `dev`/`holdout` 분리 확인 후 동결.
- 신예림: 의도된 오류 유형 → Rule Engine 오류 코드 대응(README §5, 2026-11-05 확정)에 맞춰 규칙 구현, Gold Set 적격성 라벨 검토, 문서 seed 시 `document_id`·`sha256` 발급.
- 유수환: 1차 검수 완료(2026-11-05, README §7 — xlsx 17칸, PDF 2건 수정). E2E 시연 시나리오를 이 데이터 기준으로 작성.

### 열린 질문
- 저장 위치를 `backend/dummy_data/`로 확정할지
- Gold Set 저장 형식 (xlsx 유지 또는 CSV/JSONL 분리)

### 보강 (2026-11-05) — 데이터 기대값 확정
담당자 동의로 아래를 확정했습니다. 상세는 [backend/dummy_data/README.md](../backend/dummy_data/README.md) §5·§6.
- `필수 첨부 누락`·`원자료 일부 누락` → `DOC_MISSING` (신예림)
- 승인상태 `합성 예시`·`개선 계획` → 발효로 판정, `초안`·`검토중`·`미승인` → `UNAPPROVED` (신예림)
- 메타데이터 필터에서 값이 `공통`·`해당 없음`인 문서는 필터 통과 (최윤지)
- Gold Set G048: 정답 DOC-109, DOC-075·076·090은 hard negative (최윤지)

---

## ADR-010. Backend 공통 API 앱 구조와 담당자별 라우터

- **상태**: 검토 중
- **날짜**: 2026-11-05
- **관련 PR**: #

### 내용
- FastAPI 앱 하나(`backend/app/main.py`)를 두고, 담당자별 라우터 파일(`backend/app/api/<영역>.py`)을 `ROUTERS`에 한 줄씩 등록합니다 (ADR-001 스택 범위 안). 공통 앱은 신예림이 먼저 구성했습니다 (2026-11-05 최윤지 제안, 팀 합의).
- **요청 1건 = 트랜잭션 1개**: 모든 라우터는 `TransactionalRoute`를 써서, 처리기가 정상으로 끝나면 **응답을 돌려주기 전에** commit합니다. commit이 실패하면 성공 응답 대신 오류가 나갑니다 (contracts §5-D).
- 오류는 contracts §2 형식으로 통일하고, 모든 응답에 `X-Request-ID`를 붙입니다. 도메인 예외는 공통 표(`DOMAIN_ERRORS`)에서 HTTP 상태·코드로 바꿉니다.
- 요청 주체(actor)는 **임시로** 헤더(`X-Actor-Id`, `X-Actor-Role`, `X-Actor-Department`)에서 읽습니다 (MOCK, contracts §1 TBD).
- 추가 의존성: `fastapi`, `uvicorn`, `httpx`(테스트용).

### 배경
- PDF Parser(최윤지)와 Context Checker·Rule Engine(신예림)을 실제 증빙 제출에서 함께 호출하려면 API 서버가 필요합니다.
- 진입점은 한 명이 먼저 만들고 각자 독립 라우터에서 작업해야 충돌이 적습니다.
- FastAPI의 `yield` 의존성에서 commit하면, commit이 실패해도 클라이언트는 200을 받는 것을 확인했습니다(정리 코드가 응답 뒤에 실행됨). 그래서 commit 위치를 라우트 처리기 안(응답 직전)으로 옮겼습니다.

### 영향
- 각 담당자는 자기 라우터 파일을 만들고 `ROUTERS`에 등록합니다. 사용법은 [api.md](api.md).
- 404·422의 오류 코드(`NOT_FOUND`, `VALIDATION_ERROR`)와 동시 수정 충돌 표시는 2026-11-06 세 명 합의로 contracts §2에 확정했습니다. 동시 수정 충돌은 `409 ROW_VERSION_CONFLICT`로 바꿨습니다(예전 `INVALID_STATE_TRANSITION` + `STALE_VERSION`).
- `ai/`(최윤지) 패키지를 백엔드에서 import하는 경로 설정은 검색 라우터를 연결할 때 정합니다.

---

## ADR-011. MVP 개발 범위 — 인증·권한 관리 고도화 제외, 핵심 업무 흐름 유지

- **상태**: 채택 (2026-11-10 — 2026-11-06 최윤지 정리·유수환 보강, 2026-11-09 신예림 확인(P6 확정·최소 역할 검사 MVP 포함), 2026-11-10 최윤지 P6 동의)
- **날짜**: 2026-11-06 (채택 2026-11-10)
- **관련 PR**: #96 · #97 · #98(최소 역할 검사) · #100 · #133(ADMIN 업무 행동 차단)

### 내용

```
[MVP에 넣음 — 핵심 업무 흐름 전부]
 요청 접수 → Action Item 추출(LLM) → 담당자·책임자 배정 → RAG 증빙 검색
   → Rule Engine 검증 (Error Ticket·Context Checker 포함) → 책임자 검토·반려
   → QA 공개 승인 → 일정 배치·알림(APScheduler) → Front Room 문서 제시·결과 표시
   → ZIP Export          (모든 단계는 Audit Trail에 기록)

[MVP에 넣음 — 최소 역할 검사 (2026-11-09 신예림 확인)]
 공개 승인·무효화 = QA만 · 책임자 검토 결정 = 그 건의 reviewer_id만 · 문제 보고 = 그 건의 담당자만
 일정 배치·취소 = SCHEDULER만 · 감사 종료 = QA_HEAD만 · ADMIN = 문서·업무 행동 없음 (403)

[향후 고도화로 넘김]
 로그인·회원가입·실제 인증 / RBAC·사용자별 ACL 고도화 / 관리자 인원 등록 API·화면과 ADMIN 사용
```

- **시연 사용자**: `people` 테이블에 시드한 고정 Mock 인원 9명(`backend/app/demo_people.py`, `python -m scripts.seed_people`)을 씁니다. 왼쪽 사이드바 프로필의 시연용 역할 전환(contracts §1)으로 사람·역할을 고르고, 이것은 로그인이 아닙니다.
- **그대로 두는 것**: `people`·`default_assignees` 테이블, 모든 API 앞의 공통 요청 주체 확인(미등록·비활성·역할 불일치 403), 기존 검색 ACL·문서 접근 검증 코드, 역할 값 `ADMIN`(contracts §1). 이미 만든 검증을 무리하게 지우지 않습니다.
- **고도화로 넘기는 것**: 인원 관리·기본 담당자 표 API(`/api/v1/people...`, `/api/v1/default-assignees...`)와 그 화면, `PERSON_*`·`DEFAULT_ASSIGNEE_CHANGED` 이벤트 기록. MVP에서 인원·기본 담당자를 바꾸려면 시드 데이터를 고치고 시드 스크립트를 다시 실행합니다.
- **상태 값은 바꾸지 않습니다** (contracts §4.1, 7개). 책임자 검토는 기존 `QA_REVIEW`, 공개 승인은 QA가 문서 버전 단위로 따로 합니다 ([제안 문서](proposal-assignment-front-room.md) P6·P7). **P6 확정 (2026-11-10, 최윤지 동의)**: ① `QA_REVIEW`의 승인·반려는 **그 Action Item의 `reviewer_id`** 만 합니다 (아니면 403 `NOT_ITEM_REVIEWER`). ② 화면·문서 용어는 "QA Review" 대신 **"책임자 검토"** 입니다. ③ `reviewer_id`가 없으면 **임의로 배정하거나 검토 완료로 처리하지 않습니다** — 서버는 결정을 거부(403)하고, 책임자 지정이 필요한 상태(`needs_reassignment`, 담당자 변경·재배정 §3.1)로 다룹니다. `ASSIGNED`부터는 DB CHECK가 `reviewer_id`를 필수로 둡니다. ④ 알림(최윤지)은 보낼 때 최신 `reviewer_id`를 다시 읽습니다.

### 배경
- 남은 개발 기간에 인증·권한 관리까지 만들면 핵심 업무 흐름을 끝까지 시연하지 못할 위험이 있습니다.
- 실제 인증 없이도 신뢰성 목표(ADR-003)는 유지됩니다. 미승인 문서의 외부 공개는 Release Gate(ADR-006)가 막고, 중요 작업은 Audit Trail에 남습니다. 다만 요청 주체는 헤더로 받는 Mock이라, 담당자·책임자·QA 확인은 **시뮬레이션 수준**입니다(헤더를 바꾸면 통과할 수 있음).
- **보완 (2026-11-09 유수환 제안, 공유 중)**: 인원 **읽기 전용** 조회(`GET /api/v1/people`)는 MVP에 넣습니다. 화면이 담당자·책임자 이름을 보여 주고 담당자 변경 창에서 고를 사람을 보여 주려면 DB의 활성 여부가 필요하기 때문입니다. 기존 `people` 테이블을 읽기만 하므로 마이그레이션은 없고, 등록·수정·비활성화(관리자 API)는 그대로 고도화입니다.
- 검토한 대안: 책임자 확인과 QA 최종 검토를 별도 상태로 나누는 방식(상태 8개). 상태 머신·DB 제약·화면을 모두 바꿔야 해서 MVP에서는 택하지 않았습니다 (2026-11-07 유수환).

### 영향
- 문서: [proposal-people-registry.md](proposal-people-registry.md) §7·§8, contracts §3 API 표·§3.1·§6.1의 인원 관리 항목에 "MVP 제외(고도화)"를 표시했습니다.
- 코드: 바뀌는 것 없음. 시연 구성에서 QA 공개 승인자(`head-1`)는 담당자·책임자와 다른 사람이며, 이 조건은 시드 검사(`demo_people.validate`)가 확인합니다. 서버가 강제하는 규칙은 아닙니다.
- 팀원 작업: 신예림 — 문서 제시 API의 ADMIN 403은 이미 구현되어 있어 그대로 둡니다. 최윤지 — 알림은 `NOTIFICATION_SENT`로 기록하고 보낼 때 최신 `reviewer_id`를 읽습니다 (2026-11-10).

---

## ADR-012. Gold Set v2 E0를 검색 평가 공통 기준선으로 사용

- **상태**: 채택 (검색 평가 담당 최윤지, 2026-11-09)
- **날짜**: 2026-11-09
- **관련 PR**: #

### 내용

- 검색 구성을 비교하는 모든 실험의 공통 기준선은 **Gold Set v2 Dev30 E0**입니다 ([ai/rag_gold_v2](../ai/rag_gold_v2/README.md)).
  - 평가 문항: Gold v2(PR #99) `split=dev` 30문항. Holdout 18문항은 최종 평가 전까지 열람·실행하지 않고, 워크북 `RAG검증연결` 19문항은 평가 범위가 아닙니다.
  - 코퍼스: 저장된 STEP 1 structure 코퍼스(1,393청크/109문서, 태그 `…:a294c9f1611c0820`). 재색인하지 않고 `rag_service.compat` 호환성 검사(probe cosine ≥ 0.9999 후보값)를 통과해야 실행합니다.
  - 검색: `hybrid_doc`, BM25·Dense 청크 상위 50, 문서 RRF k=60. Scope ON을 기본 비교, OFF는 보조.
  - 지표: Hit·Recall·MRR @5·@10, Hard Negative는 전체와 Scope 통과분을 구분.
  - 설정은 `freeze`로 고정합니다(sha256 `fb94c546…f7de`). 질문별 기준 Top 10·지표는 `ai/rag_gold_v2/reference/e0-dev30.json`, 재현 확인은 `python -m rag_gold_v2 verify`.
- 라벨 검토 대기 문항(G004·G016·G018·G026)은 제외하지 않고 표시만 합니다. → **2026-11-11 갱신:** Gold v2 검수가 완료됐습니다(최윤지 확인). 정답 라벨·E0 결과는 그대로이며, `LABEL_REVIEW_PENDING`과 기준 결과의 `label_review_pending`은 E0 고정 당시 기록으로 유지합니다(`frozen_config()`에 포함되어 바꾸면 config sha256이 달라짐, 11/12 안건 8 최윤지·신예림 합의). 검색 결과가 좋다는 이유로 Gold 정답을 바꾸지 않습니다.
- Gold v1 시기 실험 수치(STEP 2 E1/E2, E3, E4, X 시리즈)는 v2와 직접 비교하지 않습니다. main에서 v1 전용 실험 코드 `ai/rag_e3`, `ai/rag_e4`(+`ai/tests/test_rag_e4.py`)를 지웠습니다. Git 이력과 `backup/rag-work-20261108`에 남아 있습니다.
- 유지: `ai/rag_cpu_compat`(임베딩 호환성 근거, PR #73), `ai/rag_step2/experiments.py`(HTTP E2E `--offline-expected` 형식 의존).
- 기준선 측정값(2026-11-09, RTX 4070 Laptop, torch 2.11.0+cu128): Scope ON·OFF 모두 Hit@5 1.000, Recall@5 0.983, MRR@5 0.933, Recall@10 1.000. 실측 1회이며 측정 조건은 `ai/rag_gold_v2/README.md`에 있습니다.
- E1(bge-reranker-v2-m3로 Top 10/20 재정렬)은 Dev30에서 E0 대비 유의한 개선이 없고(부호검정 p=1.0) Top 20에서는 Recall@5가 내려가 **채택하지 않았습니다**. E1 코드·결과는 main에 넣지 않고 작업 브랜치에만 둡니다.

### 배경
- Gold v2(PR #99)에서 48문항의 질문·정답이 모두 바뀌었고, 이전 실험들은 서로 다른 임베딩 태그(GPU `a294…`, CPU 재색인 `975037…`)에서 측정되어 수치를 이어서 비교할 수 없었습니다.
- 팀원이 같은 조건으로 실험하려면 고정 설정, 질문별 기준 결과, 재현 확인 방법이 main에 있어야 합니다.
- 검토한 대안: 기준 결과를 README 수치로만 남기는 방식. 질문별 순위가 없어 재현 여부를 판정할 수 없어 택하지 않았습니다.

### 영향
- 코드: `ai/rag_gold_v2/` 추가(오프라인 평가, 검색 서비스가 import하지 않음), `ai/tests/test_rag_gold_v2.py` 추가, `ai/rag_e3`·`ai/rag_e4`·`ai/tests/test_rag_e4.py` 삭제. PDF 파서·청커·임베딩·DB·검색 엔진·검색 API·프론트엔드는 바꾸지 않았습니다. DB 스키마·API·공통 계약 변경 없음.
- 문서: `ai/README.md`, `ai/rag_step1/README.md`, `ai/rag_step2/README.md`, 루트 README의 v1 평가 설명을 이 기준선에 맞게 정리했습니다.
- 재현 제약: 기준 코퍼스 DB는 현재 최윤지 로컬 컨테이너에만 있습니다. 공유 방법(백업 복원 또는 같은 버전 GPU 재색인)은 `ai/rag_gold_v2/README.md` §3에 있으며, GPU 재색인·CPU 인코더로 Top 10이 같은지는 미측정입니다.
- 팀원 작업: 유수환(Gold v2 작성, PR #99) — dev 4문항(G004·G016·G018·G026) 라벨 범위 검토 요청. 신예림 — 없음(검색 결과는 Rule Engine·Release Gate·QA 판단에 쓰지 않는 원칙 유지).

---

## ADR-013. 본문 근거 질문 확장 세트 Gold Content v1 (Gold v2·E0 동결 유지)

- **상태**: 검토 중 (질문 작성 신예림, 평가 코드 최윤지, 2026-11-11 세 명 추가 동의)
- **날짜**: 2026-11-11
- **관련 PR**: # (평가 코드·데이터 파일은 최윤지 PR에서)

### 내용

- 검색 평가에 **본문 내용을 묻는 질문 12문항**(G049~G060)을 별도 확장 세트 **Gold Content v1**로 추가합니다.
  - 예: "새 공급업체 원료로 바꾸는 변경은 요청 등록부터 현장 적용 가능일까지 단계별로 언제 승인됐나요?", "장기 보관 조건에서 4주차에 측정한 pH·함량·수분은 각각 얼마였나요?"
  - `query_type`은 새 값 `content_fact`. 각 문항에 정답 문서(`relevant_doc_ids`), 함정 문서(`hard_negative_doc_ids`), 범위(`metadata_filters`), 답(`answer`), 근거(`evidence[{doc_id, page, quote}]`)를 둡니다.
  - 분할: **dev 8 / holdout 4**. holdout은 G052·G055·G057·G060이며, Gold v2 holdout과 같이 최종 평가 전까지 실행하지 않습니다.
- **Gold v2(48문항)와 E0 기준선은 그대로 동결합니다.** xlsx의 Gold Set 시트, `load_dev_gold`의 dev 30·holdout 18 검사, `e0-dev30.json`의 `gold_sha256`·`config_sha256`을 바꾸지 않습니다. Content v1은 xlsx가 아닌 별도 파일 **`backend/dummy_data/content_v1/content_v1.json`**에 둡니다(2026-11-11 최윤지 결정). 같은 109건 문서를 대상으로 하는 확장 평가셋이라, Gold v2 워크북·합성 PDF와 같은 원본 데이터 위치(`backend/dummy_data/`)의 하위 폴더로 통일합니다.
- 평가: 최윤지가 E0 실행에 **별도 옵션**을 추가해 같은 E0 설정으로 Content v1을 측정합니다. 문서 검색 평가(Hit·Recall·MRR)와 근거 검색(Evidence Retrieval, 근거 페이지) 평가에 함께 씁니다. 질문 유형에 따라 문서 검색과 본문 근거 검색·요약을 나누는 라우팅 실험(검토 중)에서 Gold v2와 Content v1을 구분해 사용합니다.
- 검색 결과가 좋다는 이유로 Content v1 정답을 바꾸지 않습니다(ADR-012와 같은 원칙). 정답 변경은 두 라벨 담당자 동의 + 이 ADR 갱신.

### 작성 방법 (재현·검토용)

- 코퍼스: main `7140539`의 `backend/dummy_data` PDF 109건(451페이지). 평가 힌트 제거(a538511) 이후 판입니다. 팀 Drive의 PDF 압축본(2026-11-05 12:59 업로드)은 힌트 제거 전 판이라 쓰지 않았습니다.
- 페이지별로 텍스트를 뽑아(`pdftotext -layout`), 여러 문서에 똑같이 나오는 서식 문단은 빼고 **그 문서에만 있는 문장**(날짜·수치·코드)으로 질문을 만들었습니다. 질문에는 문서번호·문서명을 쓰지 않았습니다(정답 문서 제목과 겹치는 단어는 "원자재·안정성·L-2507" 같은 일반 단어뿐).
- 답 문구를 451페이지 전체에서 검색해, 같은 사실이 있는 문서는 모두 정답에 넣었습니다(예: G051 = DOC-056·058·061). 같은 내용의 다른 Lot·미승인 초안·공개 제한 문서는 함정 문서로 표시했습니다.
- 질문은 문서를 본 뒤 작성했으므로, 검색 결과를 보고 고르거나 고치지 않았습니다(작성 시점에 Content v1로 검색을 실행하지 않음).

### 변경 이력

- **2026-11-11 G060 질문 수정 (유수환 독립 검수)**: 원래 질문 "파일 이름에 버전이 적혀 있으면 그걸로 현행본이라고 판단해도 되나요?"는 예/아니오 판정형이라 Gold v2에서 뺀 G028·G031·G033과 같은 모양이었습니다. 사실을 묻는 질문 "문서가 현행본인지 확인할 때, 파일 이름 대신 어떤 항목들을 함께 봐야 하나요?"로 바꿨습니다.
  - 답: 본문 문서번호·개정번호·승인 상태·시스템 효력상태. 근거는 그대로 DOC-010 p3(근거 문장만 답 문장으로 교체). 이 답 문장은 451페이지 중 DOC-010 p3에만 있습니다.
  - 함정 문서에 DOC-017 추가("파일명 변경으로 기록의 원본성을 주장하지 않는다" 문장이 있음). 분류 "판단 원칙" → "확인 항목". split(holdout)은 그대로입니다.
  - Content v1은 아직 실행하지 않았으므로, 검색 결과를 보고 바꾼 것이 아닙니다.

### 배경

- Gold v2 dev 30문항은 `document_by_id` 8, `document_by_description` 13 등 **문서를 찾는 질문**이 대부분이라, 제목·문서번호 일치만으로도 점수가 높게 나올 수 있습니다(E0 MRR@5 0.933). 실무 질문은 "변경 승인은 언제 났나요?"처럼 문서 안의 사실을 묻는 경우가 많습니다.
- 검토한 대안: Gold Set 시트에 12행을 바로 추가 → dev·holdout 개수 검사와 E0 기준의 xlsx 해시가 깨져 기준선 재현이 불가능해 택하지 않았습니다.

### 영향

- 코드: 이 ADR 자체는 코드 변경 없음. 데이터 파일(`backend/dummy_data/content_v1/content_v1.json`, 신예림 작성본)·로더·E0 옵션·테스트는 최윤지 PR에서 추가하며 기존 E0 재현(`verify`)에 영향이 없어야 합니다.
- 폴더: `backend/dummy_data/`는 유수환 담당(합성 문서 최종 검수, ownership.md)이라, 하위 폴더 추가를 유수환에게 알립니다. 기존 xlsx·PDF는 바꾸지 않습니다.
- DB 스키마·API·공통 계약 변경 없음. 검색 결과는 증빙 적격성·공개 승인이 아니라는 원칙(contracts §0) 유지.
- 측정: Content v1 검색 성능은 **미측정**입니다(최윤지 옵션 추가 후 측정).
- 팀원 작업: 최윤지 — 데이터 파일 배치, 평가 코드·옵션, 측정 / 신예림 — 질문·근거 라벨(완료), 이 ADR / 유수환 — `backend/dummy_data/` 하위 폴더 추가 확인(기존 xlsx·PDF 변경 없음).

---

## ADR-016. Action Item 추출 기본 모델 GPT-5.4-mini 전환 (v2.1.1)

- **상태**: 검토 중 (최윤지 작성, 유수환 Action Item 코드 수정 동의, 신예림 검토 필요)
- **날짜**: 2026-11-13
- **관련 PR**: #162 (추출 개선·기본 모델 전환. request_text·게이트는 #161)
- 참고: main(`655b152`)에 ADR-014·015가 있어 번호를 016으로 둡니다.

### 내용

- Action Item 추출의 `LLM_MODEL` 기본값을 `gpt-4o-mini` → **`gpt-5.4-mini`**로 바꿉니다(`app.action_items.openai_client.DEFAULT_MODEL`). `LLM_MODEL=gpt-4o-mini`로 이전 모델을 계속 쓸 수 있습니다.
- 추출기는 `action-item-extraction/v2.1.1`: 프롬프트 문구는 v2.1(sha256 `eb8637ed…`)과 같고, Python 후처리에 범위 칸 형식 보정(STEP 10)과 같은 업무 중복 항목 합치기(같은 문장·같은 증빙 유형·같은 범위, STEP 11)가 있습니다. request_text는 원문 보존 규칙(contracts §3.1) 그대로입니다.
- 이 결정은 Action Item 추출 모델만 다룹니다. Jev 라우팅과 근거 답변(PR #154·#152로 main 병합: 외부 답변 생성 없음, 로컬 모델 전용 — ADR-004 확장 제안, contracts §0-3·§5-J)은 바꾸지 않습니다.
- 보안: 추출 호출에는 시스템 프롬프트와 감사관 요청문만 보냅니다(contracts §0-3의 외부 전송 허용 항목 "감사 요청문 → 외부 GPT"). 사내 문서 본문·검색 결과는 보내지 않습니다(테스트 `test_openai_client.py`).

### 배경

- 개발 데이터(Dev38·X·K·H·T, 반복 튜닝에 사용, Holdout22 미사용) 측정, 2026-11-13, gpt-5.4-mini 3회 × 2세트:
  - 업무 기준 B0 E2E strict(게이트 포함): Dev38 97.4% / 97.4%, T 90.7% / 92.0% — 같은 조건 gpt-4o-mini + v2.1은 87.7% / 85.3%, 기존 v2(gpt-4o-mini) 23.7% / 20.0%
  - main 추출 평가(X): 18/18, 18/18. Dev38 Scope 일치 100%, 질문 누락 0%, 과분할 0%
  - 남은 실패: G050(Gold 질문 원문도 B0 26위, 검색 과제), 지시어 없는 식별자 상속 누락(T03·T06), 증빙 유형 선택 흔들림(G012 등)
- 검토한 대안: gpt-4o-mini 유지(Deprecated, E2E 낮음), gpt-5.6-terra(운영 클라이언트의 temperature 0을 거부해 미평가), 프롬프트 추가 수정 v2.1.1-후보(과분할·request_text NULL 증가로 기각).
- 비용·지연(공시 단가 추정, 216회): gpt-5.4-mini 약 $0.166 / 평균 1.3초, gpt-4o-mini 약 $0.036 / 2.8초.

### 영향

- 코드: `openai_client.py` 기본값, `extraction.py` 후처리·버전. API·DB 스키마·마이그레이션 변경 없음.
- 운영: `LLM_MODEL`을 비워 둔 배포는 다음 추출부터 gpt-5.4-mini를 씁니다. `ACTION_ITEMS_EXTRACTED`의 `model`·`prompt_version` 값이 바뀝니다.
- 남은 확인: 독립 평가 세트 측정(미측정), 유수환·신예림 검토.

---

## ADR-017. Action Item 추출 v3 · request_text v3 (공유 문장만 LLM 분리)

- **상태**: 검토 중 (최윤지 작성). **유수환(Action Item·request_text 코드 영역)·신예림(Audit Trail payload·contracts) 사전 검토·합의 없이 병합** — 2026-11-14 최윤지 결정(월요일 최종 발표 일정), 팀 공유는 2026-11-16(월) 예정. CLAUDE.md 규칙 6·7·13의 사전 합의 절차를 거치지 않았으므로 공유 뒤 반대 의견이 있으면 되돌리거나 수정합니다.
- **날짜**: 2026-11-14
- **관련 PR**: 브랜치 `feature/action-item-extraction-v3`의 PR (PR 번호는 GitHub 기록 참조)

### 내용

- **분리 원칙**: Action Item 하나 = 독립적으로 처리하고 완료 여부를 판단할 수 있는 요구사항 하나. 문서 개수·유형 개수로 나누지 않습니다.
- **추출 `action-item-extraction/v3`** (`app.action_items.extraction`): 출력 스키마·`ExtractionResult`·범위 칸 보정·부서 분리(`departments_for`)는 그대로입니다.
  - 프롬프트 = 진단 V3 후보 2(sha256 `fe26d819…`): 증빙 유형 설명 확장(문서목록의 기록 종류), 답이 담긴 자료 자체의 유형만 고름(주제 단어로 더하지 않음), 조사 기록+후속 CAPA·같은 시험 결과 묶음은 1건, 서로 다른 이름의 자료는 나눔, QI·절차 질문도 대상, 나눈 항목의 description은 그 부분.
  - 후처리 Q1: 요청 대상인 문서번호의 유형이 코드에 있으면 다른 부서로 가는 덧붙은 코드를 뺌(코드를 더하지 않음). 번호 바로 뒤에 '후속·관련·건의·에 대한' 등이 오면 상위 사건 식별자로 보고 Q1에 쓰지 않음.
  - Q1b: DEVIATION+CAPA인데 업무 문장에 일탈·조사 자료를 가리키는 말(조사·일탈·편차·원인·이상·보고서·평가, '효과성 평가·확인' 제외)이 없으면 DEVIATION을 뺌 — DEV 번호가 적혀 있다는 이유만으로 유형을 더하지 않음.
  - Q2: 같은 문장·같은 범위의 DEVIATION 항목+CAPA 항목은 1건. 단 CAPA 쪽이 효과성 평가·확인을 따로 요청하면 나눠 둠.
- **request_text v3** (`app.action_items.request_text_v3`, 생성 규칙 `request-text/v3-gpt-split-rule-v1.1`): C0(`app.action_items.request_text`, 그대로)를 먼저 쓰고, 여러 Action Item이 같은 문장을 공유할 때만(C0가 비운 SHARED_SENTENCE·UNRESOLVED 2건 이상 포함) 같은 LLM으로 항목별 검색어를 나눕니다(프롬프트 `request-text-split/v1` = 진단 `b2plus-request-text/v1`, sha256 `845645…`).
  - 결정적 검증 v1.1: item_id 일치, 원문에 없는 식별자·단어 금지, 내용 단어 2개 이상, 공통 문장의 문서·일탈 번호 유지(RM-·SUP-는 대상 속성이라 제외). 항목 범위 값이 빠지면 앞에 붙임.
  - 실패하면 1회 재생성, 그래도 실패하면 C0로 fallback(공유 문장 또는 `null`). LLM 오류도 fallback이며 요청 등록은 계속됩니다.
  - 부서 분리 형제(같은 LLM 항목)는 분리 대상에서 빼고 같은 문장을 씁니다(형제만 있으면 LLM 호출 없음).
- 이유 코드·payload 키: contracts §3.1·§6.1 (`GPT_SPLIT`·`GPT_SPLIT_SCOPE_PREPENDED`·`GPT_FALLBACK_C0`·`GPT_FALLBACK_NONE`, `request_text_model`·`request_text_prompt_version`·`request_text_gpt_calls`·`request_text_fallbacks`).
- 바꾸지 않은 것: `POST /api/v1/audit-requests` 요청·응답 구조, `description`·`evidence_type_codes`·범위 칸, 부서 매핑·담당자 배정, 검증 게이트, B0 검색, Jev, ACL·Scope, DB 스키마.
- 보안: 외부 LLM에는 감사 요청문과 그 요청문에서 추출한 항목의 제목·증빙 유형 코드·범위 값만 보냅니다. 문서 본문·문서 제목·검색 결과는 보내지 않습니다. 규제 적합성·적격성·승인 판단에 쓰지 않습니다.

### 배경

- 진단(최윤지 로컬 진단 코드 — 진단 코드·라벨·실행 결과는 이 병합에 **포함하지 않음**, 아래 수치는 그 결과의 요약; 합성 데이터 110문항 + 추가 10 = 120 후보, **in-sample** — 2026-11-14 사용자 지시로 holdout·Final 포함 전체를 분석·튜닝에 사용, 독립 검증 아님), gpt-5.4-mini 3회, B0 = 로컬 CPU 코퍼스(E0와 같다고 주장하지 않음), 라벨 v2.2(원칙 IND, 사용자 결정 15건 + Claude 제안 105건):
  - 추출(후처리 후): 개수 일치 OPS v2.1.1 0.853 → V3 0.931, 커버리지 0.983 → 1.000, 유형 F1 0.906 → 0.964(운영 통합본 0.967, G023 Q1b 반영), 식별자 정확도 1.000 유지.
  - E2E(요구사항 단위, best item): Recall@5 0.925 → 0.951, MRR@5 0.840 → 0.873, strict 0.822 → 0.928.
  - 운영 통합 코드 재현(저장된 V3 GPT 출력 360회 재생): Action Item 357/360 동일(차이 3회 = G023 Q1b, 의도한 변경), request_text 360/360 동일, LLM 분리 호출 41 → 36(형제 제외), B0 Recall@5·MRR@5 116문항 모두 동일.
- 검토한 대안: V3.1(규칙 문구 교체)·V3.1b(documents·completion_condition 스키마)·V3.1c(규칙 9)는 오류 위치만 바뀌고 V3보다 나은 것이 없음(신뢰구간 0 포함). B1(모든 항목 LLM 재작성)은 단일 항목 원문을 바꿔 손해.
- 알려진 오류(V3에서 그대로, 성공으로 보고하지 않음): 같은 유형 분리 S2·X4·S5·G088·S3, 병합 S4, 유형 추가→부서 분리 G012·G046, 유형 오분류 G034·G036·G059·G070·G071·G087·G101, 불안정 G041, B0 검색 G006·G049·G050·G051·G052·G055·S1 (회귀 기준선 파일은 진단 자료와 함께 병합 범위 밖).

### 영향

- 코드: `extraction.py`(프롬프트·후처리·내부 칸 `source_item`), `request_text_v3.py`(신규), `audit_requests.py`(연결·payload 키), `openai_client.py`(설명). API 응답 구조·DB 스키마·마이그레이션 변경 없음.
- 운영: 다음 추출부터 `prompt_version = action-item-extraction/v3`. 공유 문장이 있는 요청은 LLM 호출이 1~2회 늘어 등록 지연이 늘 수 있음(미측정). `LLM_MODEL`이 분리 호출에도 쓰임.
- 테스트: `extraction_cases.json` X3 기대값을 2건(DEVIATION / CAPA)으로 바꿈(사용자 결정, docs/e2e-demo-scenario.md §4 함께 수정).
- 남은 확인: 독립 평가 세트 측정(미측정), 유수환·신예림 검토(미완료), 등록 지연·부하 측정(미측정), 실제 운영 코퍼스를 쓰는 API E2E(미수행 — API E2E 테스트는 메모리 코퍼스, 실제 GPT 스모크의 B0 확인은 로컬 CPU 코퍼스로 진단 코드에서 수행).

---

## 새 항목 양식

```markdown
## ADR-014. 사내 문서 열람 ACL 삭제 — 외부 공개는 Release Gate만

- **상태**: 채택 (2026-11-12 팀 합의 — 유수환 전달)
- **날짜**: 2026-11-12
- **관련 PR**: #
- **배경**: 사람별 검색 허용 권한표(MOCK, 시연 9명 + 테스트 사용자)는 정책이 끝까지 TBD였고, 시연에서는 9명 모두 전체 허용이라 실제로 막는 것이 없었습니다. 화면에서는 열람 권한 문구가 공개 승인(외부 공개)과 섞여 혼란을 줬습니다.
- **결정**
  1. **문서는 사내 모든 직원이 검색·열람합니다.** 등록·활성 직원(`get_actor`, people 표)이면 모든 문서(공개 등급 무관)를 검색·PDF 열람·증빙 선택·미리 검사·티켓 근거 문장 조회할 수 있습니다. 사람별 권한표(`MOCK_SEARCH_GRANTS`)는 삭제합니다.
  2. **ADMIN은 그대로 문서 권한이 없습니다** (contracts §1). 빈 요청 주체도 거부합니다.
  3. **외부 공개는 바뀌지 않습니다.** Front Room 문서 제시·ZIP Export는 Release Gate가 요청마다 판정합니다 — 문서 공개 등급(`AUDIT_DISCLOSABLE`만) + QA 공개 승인(ACTIVE). `AUDIT_READY`(책임자 검토 통과)만으로는 제시할 수 없습니다 — **제시 기준은 같은 날 [ADR-015](#adr-015-front-room-문서-제시는-qa-공개-승인-없이-감사-대기-문서로)로 변경**: 제시는 감사 대기 + 제출 증빙이면 공개 승인 없이, ZIP은 그대로 (신뢰성 목표 "미승인 문서 외부 공개 방지", ADR-003·006).
  4. 함수 인터페이스(`search_allowed_document_ids`, `ensure_search_grant`, `readable_document_ids`, `AclDenied`)는 그대로 두어 호출 쪽(검색·증빙·파일 열람·미리 검사·조회) 코드는 바꾸지 않습니다.
- **영향**: 예전 "제한 사용자(demo-limited)" 차단을 확인하던 테스트는 새 정책(모두 열람, 없는 문서·ADMIN만 403)으로 바꿨습니다. 서비스 함수를 API 없이 직접 부를 때는 미등록 사용자 확인이 없으므로(API `get_actor`가 담당) 새 진입점을 만들 때 `get_actor`를 반드시 거칩니다.

---

## ADR-015. Front Room 문서 제시는 QA 공개 승인 없이 감사 대기 문서로

- **상태**: 대체됨 (→ [ADR-020](#adr-020-front-room-문서-제시도-qa-공개-승인-뒤--qa-fail은-공유-문서의-다른-건-승인을-풀지-않음), 2026-11-14) — 원래 2026-11-12 유수환 결정
- **날짜**: 2026-11-12
- **관련 PR**: #
- **배경**: 감사 중 감사관에게 문서를 보여 주는 사람은 담당자입니다. 책임자 검토를 통과한 문서(감사 대기)를 다시 QA가 문서마다 '공개 승인'해야 보여 줄 수 있어, 감사 현장에서 단계가 하나 더 생기고 Front Room에 "공개 승인 대기"가 반복됐습니다.
- **결정**
  1. **Front Room 문서 제시**: `AUDIT_READY`(책임자 검토 통과) Action Item의 **제출 증빙**이면 QA 공개 승인 없이 보여 줍니다.
  2. 제시도 **Release Gate를 그대로 거칩니다** (ADR-006: 외부 공개 판정은 한 곳). 문서 등록·**공개 등급(`AUDIT_DISCLOSABLE`만)**·버전·해시·파일 해시는 그대로 보고, 6단계(QA 공개 승인)만 건너뜁니다 (`require_approval=False`). 기록 `RELEASE_GATE_EVALUATED.payload.approval_checked`로 구분합니다.
  3. **ZIP Export는 바뀌지 않습니다** — 파일째 밖으로 나가므로 QA 공개 승인이 계속 필요합니다.
- **신뢰성 목표와의 관계 (ADR-003 "미승인 문서 외부 공개 방지")**: 제시의 승인 기준이 'QA 공개 승인'에서 '책임자 검토 통과 + 규칙 검증 통과 + 공개 등급'으로 바뀝니다. 제한·내부 문서는 여전히 제시되지 않고, 제출·검증·검토를 거치지 않은 문서도 제시되지 않습니다. 실제 109건 E2E(`test_release_safety_e2e`)의 "FAIL 문서는 Front Room에 나가지 않음"은 그대로 확인합니다.

---

## ADR-018. QA 검토 단계 · 담당자 PDF 업로드 · 부서 혼합 허용

- **상태**: 채택 (2026-11-13 유수환 결정 — 팀원 영역 변경 포함, 유수환이 전체 확인·승인)
- **날짜**: 2026-11-13
- **관련 PR**: #
- **배경**: 화면 피드백. 책임자 승인 뒤 QA가 문서를 보고 판단하는 단계가 없고, 일정은 책임자 승인만으로 잡혔습니다. 증빙은 검색 Top 5에서만 고를 수 있어 실제 파일을 낼 수 없었고, "Action Item 1개 = 부서 1개" 규칙 때문에 한 요청을 여러 건으로 나눠야 했습니다.
- **결정**
  1. **흐름**: 배정 완료(제출 전 `ASSIGNED`·`COLLECTING`) → (보완 중: `COLLECTING` + 열린 BLOCKING 오류) → 검토 중(`SUBMITTED`·`QA_REVIEW`, [제출]해야 들어감 — 2026-11-14 변경) → **QA 검토**(`AUDIT_READY`, QA 승인 전) → 일정 수립 중(QA 승인됨) → 감사 대기 중(일정 확정) → Front Room Pass/Fail. **DB 상태 값은 늘리지 않습니다** — "QA 승인됨" = `AUDIT_READY` + 제출 증빙이 모두 이 세션에서 공개 승인 `ACTIVE` (`app.governance.qa_check.is_qa_approved`).
  2. **QA 승인**(`POST /action-items/{id}/qa-check`, `QA` 역할): 제출 증빙마다 `approve_release`(Release Gate 조건 그대로 — 열린 BLOCKING 티켓이면 409). ZIP 직전에 문서별 공개 승인을 따로 받지 않습니다. 일정 배치는 QA 승인 뒤에만(409 `QA_NOT_APPROVED`).
  3. **QA Fail은 최종 Fail이 아닙니다**: 사유 필수, 공개 승인 무효화, `AUDIT_READY → COLLECTING`(확정 일정이 있으면 409), `created_stage = QA` `OTHER` 티켓 1건(자동 배정 → `FIX_IN_PROGRESS`). 담당자가 보완해 '수정 완료'(`RECHECK`) → 다시 제출 → 책임자 승인 → QA가 다시 판단, QA 승인 때 그 티켓 `RESOLVED`. 마이그레이션 `c4e8a1f2d907`(CHECK에 `QA` 추가).
  4. **담당자 PDF 업로드**(`POST /action-items/{id}/evidence/upload`): 그 건의 담당자만, `ASSIGNED`·`COLLECTING`만, `%PDF-` 머리·20MB까지. `DOCUMENT_STORAGE_PATH/uploads/{sha256}.pdf`로 저장(경로 조작 없음), 문서 `UPL-{sha 앞 16자}`(사내 승인 상태 `IN_REVIEW` — 발효 여부를 모르는 파일, 공개 등급 `AUDIT_DISCLOSABLE`, 범위·증빙 유형은 그 건에서)로 등록. 화면 제목 앞 `[업로드 문서]`, ZIP `manifest.csv`의 `source` 열 `업로드 문서`로 구분(2026-11-14 신예림 지적 반영), `EVIDENCE_UPLOADED` + `EVIDENCE_ATTACHED`. **규칙 엔진의 문서별 판정·문맥 검사는 하지 않고 책임자와 QA가 직접 봅니다.** Docker는 이름 있는 볼륨 `uploads`에 저장.
  5. **부서 혼합 허용**: 다른 부서 증빙이 섞여도 확정합니다. 배정은 첫 번째 증빙 코드의 부서·기본 담당자 기준, 걸친 부서는 모두 기록 (contracts §3.1).
- **신뢰성 목표와의 관계**: 외부 공개(ZIP)는 여전히 Release Gate의 공개 승인이 있어야 합니다 — 승인을 누가 언제 하는지만 QA 검토 단계로 모였습니다. Front Room 제시는 처음에 ADR-015 그대로였으나 2026-11-14 ADR-020으로 QA 공개 승인 뒤로 바뀜. 업로드 문서는 규칙 엔진 자동 판정이 없는 대신 책임자·QA 두 번의 사람 검토와 공개 승인을 거칩니다. 모든 단계는 Audit Trail에 남습니다.
- **알려진 한계**: 업로드 문서는 검색 색인에 들어가지 않습니다. 같은 파일을 다시 올리면 같은 문서를 재사용합니다.

---

## ADR-019. Front Room 감사 완료 · Fail 구분(Major/Minor) · Post-Audit 결과 지정

- **상태**: 채택 (2026-11-14 화면 피드백, 팀 확인 완료 — 유수환)
- **날짜**: 2026-11-14
- **관련 PR**: #
- **번호 메모**: `main`의 ADR-017(Action Item 추출 v3)과 겹치던 QA 검토 단계 결정은 ADR-018로 바꿨습니다 (2026-11-14 main 병합 때).
- **배경**: Front Room에서 Pass/Fail을 바로 정하기 어려운 건이 있고, Fail은 Major/Minor로 나눠야 합니다. 예전 값 `IN_FRONT_ROOM`(대응 중)은 화면에서 이미 뺐습니다.
- **결정**
  1. **결과 값 `AUDITED`(감사 완료) 추가.** Front Room 감사 대기에서 QA 서기가 감사 완료 / Pass / Fail 중 하나를 누릅니다. 기록된 건은 다른 건을 고르거나 화면을 나가면 감사 대기 목록에서 빠지고 Post-Audit로 넘어갑니다.
  2. **Fail 구분 `fail_severity`(`MAJOR`·`MINOR`) 칸 추가.** `FAIL`일 때만 값을 가질 수 있고(API 422 + DB CHECK), 없으면 '검토 중'입니다.
  3. **Post-Audit 탭 두 개.** '감사 완료' 탭은 결과가 기록된 건 목록과 필터(감사 완료 · Pass · Fail–검토 중 · Fail–Major · Fail–Minor)를 보여 주고, 감사 완료 → Pass/Fail, Fail → Major/Minor를 고릅니다. '감사 종료' 탭은 미완료·결과 미처리 목록, QA Head 감사 종료, ZIP 아이콘만 둡니다.
  4. **이력은 그대로 append-only.** 결과를 바꾸면 새 행이 쌓입니다. Action Item 상태(`AUDIT_READY`)는 바꾸지 않습니다.
  5. **마이그레이션 `5e2b9d7c1a40`**: 유수환이 작성, 마이그레이션 담당 신예림에게 공유(충돌 확인 후 이행, 사전 승인 불필요 — 2026-11-14 팀 확인). 되돌리면 Fail 구분 칸을 지우고 예전 CHECK는 `NOT VALID`로 다시 겁니다(append-only라 `AUDITED` 행을 고칠 수 없음).
- **신뢰성 목표와의 관계**: 결과 기록·변경은 모두 `FRONT_ROOM_RESULT_RECORDED`(결과·Fail 구분 포함)로 Audit Trail에 남습니다. 공개 승인·Release Gate와는 무관합니다.
- **알려진 한계**: '서기만 기록'은 화면에서만 막습니다 — 서버는 아직 그 건의 담당자(`ASSIGNEE`)도 받습니다. 감사 종료 판단(§3.5)은 결과 미처리를 보지 않습니다(화면 안내만).

---

## ADR-020. Front Room 문서 제시도 QA 공개 승인 뒤 · QA Fail은 공유 문서의 다른 건 승인을 풀지 않음

- **상태**: 채택 (2026-11-14 유수환 결정, 구현 신예림 — 브랜치 `fix/release-gate-shared-approval-presentation`)
- **날짜**: 2026-11-14
- **관련 PR**: #174, #176, #177 (신예림)
- **배경**: ADR-018로 흐름이 "책임자 승인 → QA 승인 → 일정 → Front Room"이 됐는데, 제시는 ADR-015대로 책임자 승인(`AUDIT_READY`)만 보고 있어 QA 승인 전 문서가 감사관에게 보일 수 있었습니다. 또 공개 승인이 문서 단위라, A건 QA Fail이 같은 문서를 쓰는 B건의 QA 승인까지 풀고 B에는 기록도 남지 않았습니다(신예림 확인).
- **결정**
  1. **Front Room 문서 제시도 Release Gate의 QA 공개 승인(ACTIVE)까지 확인합니다** — ADR-015의 `require_approval=False` 경로를 쓰지 않습니다. 승인 없으면 403 `NOT_APPROVED`. 화면은 QA 승인 전 감사 대기 건을 '아직 제시 불가'에 둡니다.
  2. **QA Fail 때 같은 문서를 쓰는 다른 건이 QA 승인 상태면 그 문서의 공개 승인은 남깁니다.** Fail한 건에만 상태(`COLLECTING`)·티켓·기록을 남기고, 남긴 승인은 기록 payload `approvals_kept`에 적습니다.
  3. **QA 승인은 건마다 따로 판단합니다** (2026-11-14 유수환 결정, 구현 신예림 PR #177, 마이그레이션 `9d4f7b2e6c18`). 'QA 승인됨' = `AUDIT_READY` + **그 건에 QA가 직접 승인한 기록**(`action_items.qa_approved_by`·`qa_approved_at`) + 제출 증빙 모두 공개 승인 `ACTIVE`. A건 QA 승인으로 공유 문서가 공개 승인돼도 그 문서만 낸 B건은 QA가 B를 직접 승인하기 전까지 QA 승인 전입니다(일정 배치·문서 제시 불가). 기록은 `AUDIT_READY`를 떠나면 비워지고, 다시 오면 QA가 다시 판단합니다. 응답 이름 `qa_approved`는 그대로입니다 (contracts §3.1).
- **신뢰성 목표와의 관계**: 제시와 ZIP이 같은 공개 기준(QA 공개 승인)을 쓰게 되어 "미승인 문서 외부 공개 방지"가 ADR-015 이전 수준으로 돌아갑니다.

---

## ADR-B1. 문서별 소제목·근거 요약 (백업 브랜치 초안 — 번호는 병합 논의 때 다시 매김)

> **v3 (2026-11-15, 브랜치 `backup/gpt-document-focus-v3`, 검토 중):** 출처 소제목 1개 제한을 풀었습니다. 모델은 요청을 요구사항으로 나눠
> 요구사항별 근거 줄과 요약 문장별 근거 연결을 내고(소제목·페이지·원문 칸 없음), 서버가 출처 목록·페이지를 문서 구조에서 정하고
> 문장마다 연결된 근거(+표 머리글)로 숫자 낱말 경계·라벨 연결·표 열 대조·낱말 근거율을 검사합니다(`rag_service/focus_checks.py`).
> 이유: v2.1.1 실측에서 답이 흩어진 질문의 차단(SPANS 12·UNSUPPORTED 18)과, 오프라인 변형 반례에서 요약 전체 겹침 검사가
> 덧붙인 문장의 약 절반을 통과시킨 안전 공백. 기준선 v2.1.1은 `backup/gpt-document-focus`(PR #178)에 그대로 둡니다.

- **상태**: 검토 중 (최윤지 초안, 2026-11-14). **`backup/gpt-document-focus` 전용, main 병합 안 함.** 기본 비활성
- **날짜**: 2026-11-14
- **배경**: §5-J 근거 답변은 Top 5 전체에서 청크를 골라 한 답을 만들어, 문서마다 "어느 소제목에 답이 있는지"를 보여 주지 못했습니다. 로컬 분석(43쌍, 2026-11-14)에서 청크 순위만으로 고른 문서 내 소제목 정답률(@1)은 0.558이었습니다. Qwen(로컬)이 준비되지 않을 때를 대비해 GPT-5.4-mini 백엔드를 같은 계약으로 갈아 끼울 수 있게 합니다.
- **결정 (초안)**
  1. EVIDENCE_ANSWER 자동 검색에서 Top 5 문서 **각각** 저장 청크로 본문 전체를 복원해 줄 번호를 붙이고, 문서당 1회 모델 호출로 **근거 줄 번호를 먼저** 받고 그 근거 줄만으로 쓴 요약 1개를 받습니다. 모델에는 소제목 목록·소제목 칸이 없습니다. Top 5·순위는 바꾸지 않습니다. (**v2, 2026-11-15** — v1은 소제목을 먼저 고르고 그 소제목 전체를 요약하는 방식이라 요구사항과 달라 교체. v1 결과는 보존)
  2. 서버가 근거 줄의 실제 위치로 **소제목 출처를 역매핑**하고 결정적으로 검증합니다(줄 번호 존재, 제목 줄만 고른 경우 거부, 근거가 소제목 하나 안에 있음, 근거가 PDF 페이지 원문에 있음(공백 차이 무시), 요약의 숫자·날짜·Lot·코드가 **근거 줄**에 있음, 판단 표현 없음, 근거 줄과 내용 겹침). 실패하면 소제목·요약을 보여 주지 않고 `UNVERIFIED`. 사용자 출력은 소제목 출처 1개 + 요약 1개.
  3. 백엔드는 `EVIDENCE_FOCUS_BACKEND`(`ollama` | `openai`)로 고르고, 프롬프트·스키마·검증은 같습니다. 외부 백엔드는 `EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved` 없이는 **호출 전에** 막습니다.
- **§0-3과의 관계**: 현재 §0-3은 문서 본문(합성 포함)의 외부 전송을 금지합니다. 이 초안은 §0-3을 바꾸지 않습니다. GPT 백엔드를 실제로 쓰려면 팀이 §0-3을 개정해 "외부 전송 허용 문서"를 명시해야 하며, 그 전에는 승인 스위치를 켜지 않습니다. 그래서 GPT의 실제 정확도·비용·지연은 **미측정**입니다.
- **영향**: `ai/rag_service/document_focus.py`·`openai_backend.py`(신규), `backend/app/search/answer_service.py`·`backend/app/api/action_item_evidence.py`(응답 `document_focus`, 기록 payload 키 추가 — 기능이 꺼져 있으면 기존과 같음), 프론트 `autoSearchApi.ts`·`DocumentFocusLine.tsx`(신규)·`QuickTop5.tsx`(유수환 영역, 카드 아래 한 줄), 평가기 `ai/rag_focus_eval/`, 절차 `docs/runbooks/gpt-document-focus.md`.

---

## ADR-00N. 제목

- **상태**: 검토 중 | 채택 | 대체됨 (→ ADR-00X) | 철회
- **날짜**: YYYY-MM-DD
- **관련 PR**: #

### 내용
무엇을 결정했는가

### 배경
왜 이 결정이 필요했는가, 검토한 대안은 무엇인가

### 영향
바뀌는 코드, 문서, 팀원 작업
```
