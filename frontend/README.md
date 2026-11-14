# Frontend

React · TypeScript · Vite · Tailwind CSS · shadcn/ui · React Router · TanStack Query ([ADR-001](../docs/architecture-decisions.md))

> **전체 스택(`infra/docker-compose.yml`)으로 띄우면 실제 API**가 기본입니다 (2026-11-12). `npm run dev` 단독 실행은 **MOCK**(`src/mocks/`)이 기본이고, 주소에 `?api=real` / `?api=mock`으로 바꿀 수 있습니다 (아래 [실제 API로 화면 보기](#실제-api로-화면-보기-mock-끄기)). 화면별 연결 현황은 아래 표를 보세요.

## 화면별 구현 현황 (2026-11-12, main 기준 — 시연용 초안 완료, 디자인 세부 조정은 다음 단계)

| 화면 | 실제 API 연결 | 아직 MOCK·미구현 |
|---|---|---|
| Front Room | 감사 요청 등록 → Action Item 추출·확인·확정, 감사관 선택, 문서 제시, 결과 기록(대응 중/Pass/Fail, Command Center에도 표시), 등록한 요청은 새로고침해도 대화에 다시 표시(#135) | 등록하지 않은 대화 메모(저장 API 없음, 브라우저 메모리) |
| Command Center | 요약·파이프라인·주의 3종·필터·최근 활동(15초 갱신), 하단 사무실 애니메이션 | 서버 푸시(SSE) 없음. "시연 재생"은 MOCK 모드 전용 |
| Back Room | Action Item 카드(1시간 초과 주황, 내 담당 먼저), 담당자 변경·재배정(같은 부서), 검색 패널(최윤지), 증빙·검증·QA 패널(신예림), 역할 전환 시 이전 조회·후보 초기화·`?item=` 링크 소속 검증(#134), 공개 승인 409 → 열린 티켓 바로가기(#150) | 다른 부서로 담당자 변경(§9 TBD) |
| Ready & Schedule | 일정 조회·배치·취소 (SCHEDULER만, KST 표시) | 끌어다 놓기 배치 없음 |
| Post-Audit | QA Head 감사 종료 (미완료 확인 + 사유), ZIP Export 다운로드 (QA_HEAD만, 최근 기록 5건) | MOCK 모드에서는 ZIP을 만들지 않음 (실제 API에서만) |
| 모든 화면 하단 | Room 현황 한 줄 (사무실 애니메이션과 같은 규칙) | — |
| 🔔 알림 (사이드바 프로필 아래) | Audit Trail 기록으로 계산 (15초 갱신, 읽음 여부만 브라우저에 저장) | — |

- 사이드바 구성 (2026-11-14, 상단 바 없음): 위 = 프로필(큰 사진 · 이름 · 역할·부서) + 🔔, 가운데 = 메뉴, 아래 = MOCK/실제 API 전환 · "시연용 역할 전환 — 실제 로그인 아님" · 세션 정보 · `SIMULATION / NOT FOR REGULATORY USE` 작은 표시(contracts §0-1, 맨 위 빨간 띠 대신).
- 프로필 사진은 **임시**로 사무실 현황 캐릭터를 씁니다 (실제 사진 미적용).
- 사이드바 아래 시각: MOCK 모드는 시연 대본 시각(`Day 1 · 11:31`), 실제 API 모드는 지금 한국 시각 (#134).
- 로그인은 없습니다. 사이드바 프로필(사진·이름)을 눌러 **시연용 역할 전환**으로 사람·역할을 고릅니다 (실제 인증 아님, ADR-011).

### 아직 결정하지 않은 것 (화면에 영향, 2026-11-12)

| 항목 | 지금 화면 | 결정 위치 |
|---|---|---|
| 등록하지 않은 대화 메모 저장 | 브라우저 메모리 | 테이블 필요(신예림) — 팀 결정 |
| 담당자를 다른 부서 사람으로 변경 | 같은 부서만 | contracts §9 |
| 추가 자료 요청 Action Item을 원 요청과 연결 | 연결 없음 | contracts §9 (§5-H) |
| 책임자 부재 시 `backup_id` 자동 위임 | 위임 없음 (담당자 변경으로 처리) | contracts §9 (§3.1) |
| 공개 승인 무효화 전에 내려받은 ZIP 처리 | 안내 없음 | contracts §9 (§7-7) |
| 감사 세션 시작 방식 | 시연 세션 1개 고정 (`seed_demo_session`) | contracts §9 |
| 검색 패널의 근거 참고 답변 (LLM) | 표시 안 함 | #152 PROPOSED (최윤지, 합의 필요) |
| 디자인 세부 조정 | 초안 | 다음 단계 |

## 실행과 테스트

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173
npm test           # vitest (CI에는 없음 → PR 병합 전 로컬에서 실행)
npm run typecheck  # CI frontend job과 같은 검사
npm run build      # CI frontend job과 같은 검사
```

- 환경변수는 **저장소 루트 `.env`**를 읽습니다 (`envDir: ".."`). 변수 목록은 루트 `.env.example` 참고.
- `VITE_API_BASE_URL`이 비어 있으면 `/api/*` 요청은 `localhost:8000`(FastAPI)으로 프록시됩니다.

## 폴더 구조와 담당

공용 폴더이므로 [ownership.md §4](../docs/ownership.md#4-폴더-담당)에 하위 경로를 등록하고, **다른 담당자의 경로에는 파일을 만들지 않습니다.**

```
frontend/
├─ package.json, vite.config.ts, tsconfig*.json, index.html, components.json   공용 기반
└─ src/
   ├─ main.tsx, index.css            공용 기반 (Provider · 디자인 토큰)
   ├─ shared/                        공용 — 여러 담당자가 import (변경 시 합의)
   │  ├─ contracts.ts                docs/contracts.md를 옮긴 타입 (상태·오류 코드, DocRef 등)
   │  ├─ api/client.ts               /api/v1 prefix, 공통 오류·목록 응답 처리
   │  ├─ ui/                         shadcn/ui 컴포넌트 (npx shadcn@latest add …)
   │  └─ lib/utils.ts                cn()
   ├─ app/                           유수환 — 라우터, 공통 레이아웃, SIMULATION 배너
   ├─ pages/                         유수환 — Front Room · Command Center · Back Room · Ready & Schedule · Post-Audit
   ├─ features/
   │  ├─ front-room/                 유수환
   │  ├─ action-items/               유수환
   │  ├─ back-room-frame/            유수환 — Back Room 틀 + 패널 Context (contracts §5-E)
   │  ├─ command-center/             유수환 — 요약·필터·최근 활동
   │  ├─ office-floor/               유수환 — 사무실 애니메이션 (scene.ts 규칙)
   │  ├─ room-status/                유수환 — 하단 한 줄 현황 (office-floor 규칙 재사용)
   │  ├─ schedule/                   유수환
   │  ├─ post-audit/                 유수환 — 감사 종료 (API는 신예림)
   │  ├─ notifications/              유수환 — 🔔 알림
   │  ├─ search/, pdf-viewer/        최윤지 — 검색·열람 패널
   │  └─ evidence/                   신예림 — 증빙·검증·QA 패널
   └─ mocks/                         유수환 — MOCK 데이터
```

## Back Room 패널 붙이는 법 (최윤지 · 신예림)

`BackRoomFrame`은 슬롯 3개를 제공합니다. 패널은 각자 폴더에서 만들고 `pages/BackRoomPage.tsx`의 슬롯에 넣습니다 (이 한 줄 수정은 유수환에게 미리 알림).

```tsx
<BackRoomFrame context={...} actionList={...}
  searchPanel={<SearchPanel />}        // 최윤지
  evidencePanel={<EvidencePanel />}    // 신예림
/>
```

패널 안에서는 `useBackRoomContext()`로 `audit_session_id`, `department_code`, `action_item_id`, `actor`와 **증빙 후보**를 받습니다 (contracts §5-E, 전달 방식 2026-11-06 합의).

```tsx
const { action_item_id, candidates, addCandidate, removeCandidate } = useBackRoomContext();

// 검색 패널 (최윤지): 결과마다 "후보로 보내기"를 눌렀을 때만
addCandidate({ document: hit.document, title: hit.title, relevance_score: hit.relevance_score }); // 같은 DocRef면 false

// 증빙 패널 (신예림): candidates를 보여 주고, 등록 전 후보는 "빼기"
removeCandidate(candidate.document); // 등록된 증빙은 증빙 제외 API로
```

- Action Item을 바꾸면 틀이 `candidates`를 비웁니다.
- `relevance_score`는 표시·정렬 전용입니다. 증빙 선택 API로 보내지 않습니다.

## 규칙 요약

- 상태값·필드명은 `shared/contracts.ts`(= contracts.md)를 그대로 씁니다. 화면 라벨은 자유.
- 화면에서 숨기는 것으로 권한 검사를 대신하지 않습니다. 공개 여부·적격성은 화면에서 판단하지 않습니다.
- Mock은 `src/mocks/`에 두고 `MOCK` 표시를 남깁니다.

## 실제 API로 화면 보기 (MOCK 끄기)

`npm run dev` 단독 실행의 기본값은 MOCK입니다(다른 담당자 개발·테스트가 바뀌지 않게). 전체 스택으로 띄우면 compose가 `VITE_USE_MOCK=false`를 넣어 **실제 API가 기본**입니다 (2026-11-12). 순서:

1. 로컬 스택 띄우기: `docker compose -f infra/docker-compose.yml --env-file infra/.env up --build -d` ([infra/README.md](../infra/README.md))
2. 시드 (처음 한 번, 순서대로)
   ```bash
   docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate python -m scripts.seed_documents --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --files dummy_data
   docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate python -m scripts.seed_people
   docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate python -m scripts.seed_demo_session
   ```
3. 브라우저에서 **http://localhost:5173** 을 엽니다 (compose로 띄웠으면 실제 API. `npm run dev` 단독이면 `?api=real`을 한 번 붙임 — 그 브라우저에서는 계속 실제 API를 씁니다).
   상단 바 오른쪽에 `실제 API`가 보이면 전환된 것입니다. 되돌리기: `?api=mock` (또는 상단 바의 "바꾸기")
   - 빌드 시 고정하려면 `VITE_USE_MOCK=false`

**실제 API 모드에서 아직 MOCK인 것 / 안 되는 것 (2026-11-12)**

| 항목 | 상태 |
|---|---|
| Front Room 대화 메시지 | 등록한 감사 요청은 서버에서 다시 읽어 남음(#135). 등록하지 않은 메모는 저장 API가 없어 브라우저 메모리 — 새로고침하면 사라짐 |
| LLM 추출 | 컨테이너에 `OPENAI_API_KEY`가 없으면 `FAILED` → 원문은 저장되고 Action Item을 직접 추가해서 진행 |
| 공용 `apiFetch` 헤더 | `init.headers`를 주면 기본 `Content-Type`이 빠지는 동작은 그대로입니다(공용 파일). 지금 있는 POST·PATCH 호출은 모두 `Content-Type`을 직접 넣고 있습니다 (2026-11-10 확인) |
