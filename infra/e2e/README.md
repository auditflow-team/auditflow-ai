# Search HTTP E2E (담당: 최윤지)

실제 FastAPI 앱 · PostgreSQL · 검색 런타임(CPU BGE-M3 + BM25 + RRF + ACL)으로 `POST /api/v1/search`를 끝까지 확인하는 절차입니다.
**E2E 전용 Compose 프로젝트(`auditflow-e2e`)와 전용 볼륨**을 씁니다. 개발 DB 볼륨 `auditflow-dev_pgdata`는 건드리지 않습니다.

## 1. E2E 전용 스택

`infra/.env.e2e`(커밋 금지, `.env.*`는 Git 제외)에 값을 채웁니다. DB 이름은 반드시 `*_e2e`.

```
POSTGRES_USER=e2e_user
POSTGRES_PASSWORD=<임의 값>
POSTGRES_DB=auditflow_e2e
POSTGRES_PORT=55441
BACKEND_PORT=8001
FRONTEND_PORT=5174
SEARCH_MODEL_CACHE_DIR=<BGE-M3 5617a9f6이 있는 hf_cache 경로>
```

```bash
C="docker compose -p auditflow-e2e -f infra/docker-compose.yml --env-file infra/.env.e2e"
$C config --format json | grep auditflow-e2e_pgdata        # 볼륨 이름이 E2E 전용인지 먼저 확인
$C build migrate && $C up -d db && $C up migrate             # alembic upgrade head
$C run --rm --no-deps -T backend sh -c 'python -m scripts.seed_documents --metadata "$(ls dummy_data/*.xlsx)" --files dummy_data \
  && python -m scripts.seed_people && python -m scripts.seed_demo_session'
```

## 2. 검색 청크 복사 (재임베딩 없음)

STEP 1 structure 실험 DB의 `document_chunks`를 E2E DB로 복사합니다 (`ai/rag_service/copy_chunks.py`). 기본은 **dry run**.

```bash
export E2E_DATABASE_URL=postgresql+psycopg://e2e_user:<pw>@127.0.0.1:55441/auditflow_e2e
PYTHONPATH="ai;backend" python -m rag_service.copy_chunks --env-file .env.rag-local \
  --source-url-env RAG_STRUCTURE_DATABASE_URL --target-url-env E2E_DATABASE_URL --expect-target-db auditflow_e2e [--execute]
```

중단 조건: 원본이 읽기 전용 STEP 1 structure DB가 아님 · 원본에 다른 태그/청커·오래된 행·1024차원 아닌 벡터 · 대상 DB 이름이 `--expect-target-db`와 다르거나 `*_e2e`가 아님 · 대상 `document_chunks`가 비어 있지 않음 · 원본 문서가 대상 `documents`에 같은 id·doc_key·version·sha256으로 없음. 쓰기는 한 트랜잭션이며 건수·지문이 원본과 다르면 롤백합니다.

## 3. ACL 제한 사용자 (E2E DB에만)

시드 9명은 모두 검색 3등급이라, ACL 제한을 실제 HTTP로 보려면 코드의 검색 권한 표에 이미 있는 `demo-limited`(감사 공개 가능만)를 E2E DB `people`에 넣습니다 (테스트 픽스처 `api_people`와 같은 방식).

```sql
INSERT INTO people (person_id, name, department_code, roles, active, row_version)
VALUES ('demo-limited', 'E2E 제한 사용자', 'QA', ARRAY['ASSIGNEE'], true, 1) ON CONFLICT (person_id) DO NOTHING;
```

## 4. 실행

```bash
$C up -d backend                                             # /api/v1/health 200 확인
PYTHONPATH="ai;backend" python infra/e2e/search_http_e2e.py --base-url http://127.0.0.1:8001 \
  --db-url-env E2E_DATABASE_URL --gold "$(ls backend/dummy_data/*.xlsx)" [--offline-expected <STEP 2 e1-structure.json>]
```

스크립트는 HTTP로 감사 요청 → Action Item 2개(제한 없음 / 제품 P-02·Lot L-2508) → 확정(ASSIGNED, 담당자·책임자) → 검색을 하고,
DB는 **읽기 전용**으로만 열어 문서 메타데이터·감사 기록을 대조합니다. 검색 경로에 Mock은 없습니다.

## 5. 정리

```bash
$C down          # 컨테이너·네트워크만 삭제. E2E 볼륨 auditflow-e2e_pgdata는 남음
# E2E 볼륨까지 지우려면 (개발 볼륨과 이름이 다른지 확인 후): docker volume rm auditflow-e2e_pgdata
```

## 결과 (2026-11-06, Windows 11 + Docker Desktop, main b3981a8)

| 항목 | 결과 |
|---|---|
| E2E DB | Alembic head `cb0941825acc`, documents 109(파일 해시 109), people 9 + `demo-limited`, default_assignees 12, audit_sessions 1, document_chunks **1,393**(109문서, 1024차원, 저장 태그, 오래된 행 0, 지문 원본과 일치) |
| 검사 | **17/17 통과** |
| Action Item | 실제 API로 2건 생성 → 확정 → `ASSIGNED`, 담당자 `val-1` · 책임자 `qa-1`, `needs_reassignment=false` |
| 등록 사용자 `val-1` | Gold dev 30문항 모두 200, Top 5 DocRef(id·version·sha256 = documents)·page·snippet·rank 확인, **오프라인 STEP 2 결과와 30/30 동일** |
| 재현성 | 같은 요청 3회 결과 완전히 같음 |
| 제품·Lot 범위 | P-02 / L-2508 Action Item: 150개 hit 모두 범위 안(또는 값 없음) |
| ACL 제한 `demo-limited` | 감사 공개 가능 문서만 (제한·내부 0건) |
| 거부 | 미등록 403 `NOT_REGISTERED`, 역할 불일치 403 `ROLE_NOT_REGISTERED`, 헤더 없음 403 `NO_ACTOR`, 거부 시 `SEARCH_EXECUTED` 없음 |
| 감사 기록 | `SEARCH_EXECUTED` 93건(성공 검색 수와 같음), payload의 DocRef = 응답 hit |
| 지연 | 첫 검색 13.4초(모델 로드 + 코퍼스 적재 + 호환성 probe, 첫 요청 때 생성), 이후 p50 225 ms / p95 352 ms |

---

# Search answer E2E — `POST /api/v1/search/answer` (PROPOSED, contracts §5-J)

> ⚠️ **2026-11-13 변경 — 외부 답변 생성기 제거.** 문서 발췌는 더 이상 외부 모델(GPT-4o-mini)로 보내지 않습니다 (contracts §0-3·§5-J PROPOSED). 로컬 생성기(Qwen3-8B)가 연결되기 전까지 EA는 `UNAVAILABLE`(`LOCAL_ANSWER_NOT_CONFIGURED`)이므로 아래 `main`·`scope` 단계의 EA·인용 확인은 **현재 코드에서 통과하지 않습니다**. 로컬 생성기 연결 후 다시 측정합니다. 아래 결과는 당시(외부 GPT-4o-mini) 기록이며 고치지 않습니다.

`search_answer_e2e.py`는 위와 같은 실제 스택(복사한 B0 코퍼스, CPU BGE-M3, ACL)에서 라우팅·근거 답변을 HTTP로 확인합니다.
**격리 프로젝트**로 실행합니다(개발 볼륨·`auditflow-e2e`·공용 이미지 태그 `auditflow-dev-backend`를 쓰지 않음):
`-p auditflow-rqr` + 이미지 이름을 바꾸는 override 파일 + 별도 포트·DB 이름(`*_e2e`). 플래그·키는 이 격리 스택의
프로세스 환경변수로만 넘기고 파일에 쓰지 않습니다(키·문서 원문은 출력하지 않음).

| 단계 | backend 설정 | 확인 | 외부 호출 |
|---|---|---|---|
| `main` | `EVIDENCE_ANSWER_ENABLED=true`, `EXTERNAL_LLM_TRANSFER=synthetic_only`, 두 키 | DS(Top5 = `/search`), EA(ANSWERED, 인용 DocRef = `documents`, PDF 열람 API 200·해시 일치, 인용 페이지 존재, 인용 원문이 그 페이지에 그대로), X14 근거 없음, Scope(P-02/L-2508), `SEARCH_EXECUTED` 건수 | Jev 4, GPT-4o-mini 3 |
| `scope` | `main`과 같음 | 범위 안(P-02/L-2508) 질문이 실제로 인용되는지(DOC-047), 판단 표현 없음, 증빙 선택·티켓·공개 승인·Front Room·Action Item 불변, 감사 기록은 `SEARCH_EXECUTED`만 | Jev 1, GPT-4o-mini 1 |
| `fallback` | 무효 `TYPESAFE_API_KEY` | Jev 실패 → 200·DOCUMENT_SEARCH·Top5 유지, 거부 요청(403/409/422)에서 라우터 호출 0회(로그)·기록 0건 | Jev 실패 1(401) |
| `disabled` | `EVIDENCE_ANSWER_ENABLED` 비움 | `/search` Top5 동일, `/search/answer` = `disabled`·답변 없음 | 0 |

### 결과 (2026-11-11, Windows 11 + Docker Desktop 29.8.0, main 8a36019 + 작업 트리, 각 1회)

- `main` 20/20 · `fallback` 6/6 · `disabled` 3/3 통과. 코퍼스 1,393청크/109문서(지문 `897bd3ff8424766f`, 원본과 일치).
- EA "CHG-2507 변경 승인일과 현장 적용 가능일": 주장 2개, 인용 2건 모두 DOC-021 1페이지. X14: `NO_EVIDENCE`(MODEL_NO_EVIDENCE).
  Scope 질문(P-02/L-2508): Top5 5건 모두 범위 안, 답변은 `NO_EVIDENCE`(인용 0건이라 인용 범위 검사는 공허하게 통과).
- 지연(클라이언트 측, 1회): 첫 `/search` 14.5 s(모델·코퍼스 적재), 이후 DS `/search/answer` 397 ms, EA 3.9 s,
  근거 없음 2.1 s, Scope 2.7 s, 플래그 off 340 ms. 운영 응답 시간이 아님.
- `scope` 6/6: 범위 안 질문 ANSWERED, 인용 DOC-047(P-02/L-2508), 거버넌스 테이블·Action Item 상태 변화 없음, 감사 기록 +1(`SEARCH_EXECUTED`).
  앞의 Scope 질문 NO_EVIDENCE는 정상: Stability 문서는 P-01이라 P-02/L-2508 범위 밖.
- 실제 브라우저(시스템 Edge + playwright-core, 스크래치 환경, `VITE_EVIDENCE_ANSWER=true`, `?api=real`, 사용자 val-1):
  Back Room 검색 → AI 참고 답변 → 근거 버튼(2페이지 인용) → 기존 뷰어 'PDF 열기' → iframe `#page=2`, 페이지 칸 2,
  PDF는 내부 열람 API(권한·해시 확인)에서 받은 blob, 후보 전달 버튼 유지. 뷰어는 기존과 같이 선택 후 'PDF 열기'로 엶.
  다른 질문 1건은 NO_EVIDENCE 안내만 표시(클릭할 인용 없음).
