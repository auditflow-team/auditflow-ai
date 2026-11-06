# Frontend

React · TypeScript · Vite · Tailwind CSS · shadcn/ui · React Router · TanStack Query ([ADR-001](../docs/architecture-decisions.md))

> ⚠️ 현재 화면 데이터는 모두 **MOCK**(`src/mocks/`)입니다. 백엔드 API 연결 전 단계입니다.

## 실행

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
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
   │  ├─ room-status/                유수환
   │  ├─ schedule/                   유수환
   │  ├─ (search/)                   최윤지 — 검색·열람 패널 자리 (제안, 본인이 등록)
   │  └─ (evidence/)                 신예림 — 증빙·검증·QA 패널 자리 (제안, 본인이 등록)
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
