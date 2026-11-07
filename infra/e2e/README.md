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
