# infra — 로컬 개발용 Docker Compose (담당: 최윤지)

PostgreSQL(+pgvector) · FastAPI backend · React(Vite) 개발 서버를 한 번에 띄우는 **로컬 개발용** 구성입니다.
SIMULATION / NOT FOR REGULATORY USE — 합성 데이터 시뮬레이션용이며 운영 배포 구성이 아닙니다.

## 구성

| 서비스 | 이미지 | 역할 | 호스트 포트 (127.0.0.1) |
|---|---|---|---|
| `db` | `pgvector/pgvector:pg16` | 앱 DB. 처음 초기화할 때 `db/init/01-extensions.sql`로 `CREATE EXTENSION vector` | `POSTGRES_PORT` (기본 55440) |
| `migrate` | `auditflow-dev-backend` (`backend.Dockerfile`) | `alembic upgrade head` 한 번 실행 후 종료 | — |
| `backend` | `auditflow-dev-backend` | `uvicorn app.main:app` | `BACKEND_PORT` (기본 8000), `FRONTEND_PORT` (기본 5173, 아래 참고) |
| `frontend` | `node:22-alpine` | `npm install` 후 `npm run dev` (Vite) | backend의 `FRONTEND_PORT`로 공개 |

**실행 순서:** `db`가 healthy → `migrate`가 성공 종료 → `backend` 시작·healthy(`/api/v1/health`) → `frontend` 시작.

- `frontend`는 `network_mode: service:backend`로 backend와 같은 네트워크를 씁니다. 그래서 기존 `frontend/vite.config.ts`의 프록시(`/api` → `http://localhost:8000`)가
  그대로 FastAPI로 연결됩니다. 프론트 파일을 고치거나 CORS를 추가하지 않았습니다. 이 때문에 5173 포트는 `backend` 서비스에서 공개합니다.
- 데이터는 볼륨 `auditflow-dev_pgdata`에 남습니다. `down`으로는 지워지지 않고, **`down -v`를 실행하면 DB 데이터가 삭제됩니다.**

## 격리

- Compose 프로젝트 이름은 `auditflow-dev`로 고정입니다. 컨테이너·네트워크·볼륨 이름이 모두 `auditflow-dev` 접두어를 갖습니다.
- 기존 컨테이너·DB·볼륨(예: RAG 실험 DB 컨테이너 `auditflow-rag-step1`, 포트 55434)을 사용하거나 바꾸지 않습니다.
- 모든 포트는 `127.0.0.1`에만 공개합니다. 다른 프로그램과 겹치면 `infra/.env`에서 바꿉니다.

## 실행

```bash
cp infra/.env.example infra/.env        # POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB 를 채움 (커밋 금지)
docker compose -f infra/docker-compose.yml --env-file infra/.env config --quiet   # 설정 확인
docker compose -f infra/docker-compose.yml --env-file infra/.env up --build
```

- API 문서: http://localhost:8000/docs · 상태 확인: http://localhost:8000/api/v1/health · 화면: http://localhost:5173
- 중지: `docker compose -f infra/docker-compose.yml --env-file infra/.env down` (데이터 유지)
- 합성 문서 109건 시드(선택, 기존 시드 스크립트):
  ```bash
  docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm migrate \
    python -m scripts.seed_documents --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --files dummy_data
  ```

## PDF 파일 저장소 (`DOCUMENT_STORAGE_PATH`)

내부 PDF 열람 API(`GET /api/v1/documents/{document_id}/file`, `backend/app/governance/file_access.py`, 신예림)는
`DOCUMENT_STORAGE_PATH` 폴더에서 `documents.file_name`을 읽고, 파일 바이트의 SHA-256이 등록 해시와 같을 때만 돌려줍니다.

- `backend` 서비스에 **`DOCUMENT_STORAGE_PATH=/app/backend/dummy_data`** 를 고정값으로 넘깁니다 (`migrate`에는 넘기지 않음).
- 합성 PDF 109건은 **이미 이미지 안에 있습니다.** `backend.Dockerfile`이 `backend/`를 `/app/backend`로 복사하고
  `backend.Dockerfile.dockerignore`가 `backend/`를 허용하므로 `backend/dummy_data/*.pdf`가 `/app/backend/dummy_data`에 들어갑니다.
  그래서 볼륨을 마운트하지 않고 새 환경변수도 만들지 않았습니다.
- **호스트에서 PDF를 바꾸면 이미지를 다시 빌드해야** 컨테이너에 반영됩니다 (`up --build`).
- API가 실제로 파일을 돌려주려면 DB `documents`에 `file_name`·`sha256`이 들어 있어야 합니다. 위의 시드 명령(`--files dummy_data`)이
  컨테이너 안의 같은 파일로 둘을 채웁니다. 시드 없이는 문서가 없어 404입니다.
- 이 설정은 파일 위치만 알려 줍니다. ACL(`acl.search_allowed_document_ids`), 요청 버전·해시 확인, 실제 파일 해시 재확인, `../` 차단,
  `DOCUMENT_VIEWED`·`ACCESS_DENIED` 기록은 API 코드 그대로입니다.

### 확인 방법 (DB를 띄우지 않음)

```bash
# 1) 설정: backend에만 DOCUMENT_STORAGE_PATH가 있는지
docker compose -f infra/docker-compose.yml --env-file infra/.env config --format json \
  | python -c "import json,sys; s=json.load(sys.stdin)['services']; print({k: s[k]['environment'].get('DOCUMENT_STORAGE_PATH') for k in ('migrate','backend')})"

# 2) 이미지 빌드 (컨테이너는 띄우지 않음)
docker compose -f infra/docker-compose.yml --env-file infra/.env build migrate

# 3) backend 설정 그대로 일회용 컨테이너에서 파일 확인 (--no-deps: db·migrate를 띄우지 않음, DB 접속 없음)
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm --no-deps -T backend python -c "
import os; from pathlib import Path
d = Path(os.environ['DOCUMENT_STORAGE_PATH']); pdfs = sorted(d.glob('*.pdf'))
print(d, d.is_dir(), len(pdfs), 'PDF', all(p.read_bytes()[:5] == b'%PDF-' for p in pdfs))"
#    끝나면 run이 만든 네트워크 auditflow-dev_default는 `docker network rm auditflow-dev_default`로 지움
```

## 검증 상태 (2026-11-06)
- `docker compose ... config --quiet` 통과, 필수 변수가 비면 실행 거부 확인
- `docker compose ... build migrate`로 backend 이미지 빌드 성공
- **실제 기동 (PR #58 병합 전, 테스트 전용 env):** PostgreSQL 16 + pgvector 0.8.7, Alembic 마이그레이션(당시 head `d61b69ce8029`),
  `/api/v1/health` 200, Vite 200, 프록시 경로 `5173/api/v1/health` 200 확인. 로그에 비밀값 노출 없음. 이후 추가된 마이그레이션으로는 다시 기동하지 않았습니다.
- **PDF 저장소 (이 변경):** backend 일회용 컨테이너(`run --no-deps`, uid 10001)에서 `DOCUMENT_STORAGE_PATH=/app/backend/dummy_data`,
  PDF 109건 존재·읽기 가능, 공식 시드의 레코드 계산(`build_records`, DB 없음)으로 만든 109건 모두 API의 `read_verified_bytes`로 해시 확인 통과.
  해시 변조 → `HashMismatch`, `../` 경로·없는 파일·빈 `file_name` → `NotFound`. 컨테이너 파일명·해시가 호스트 파일, 그리고 STEP 1 실험 DB 2곳의
  `documents.file_name`·`sha256`(공식 시드로 적재, 읽기 전용 조회)과 109건 모두 같음.
- **미검증:** 실제 HTTP 요청으로 PDF API의 200 응답. 시드된 `documents`·Action Item이 있는 DB가 필요한데, 이번에는 DB 시드·변경을 하지 않았습니다.

## 현재 한계

| 항목 | 상태 |
|---|---|
| **검색 API** | `POST /api/v1/search` 라우터는 **아직 `backend/app/main.py`에 등록되지 않아** 이 구성에서 제공되지 않습니다 (검색 런타임 미연결) |
| AI 서비스 컨테이너 | **넣지 않았습니다.** ML 실행 환경은 ADR-011 초안(`ai/rag_service/ADR-011-draft.md`, 별도 AI 컨테이너 권고) 합의 후 추가합니다. backend 이미지에는 `ai/`를 넣지 않았습니다 |
| PDF 본문 검사 연결 | `PARSED_PAGES_DIR`를 설정하지 않아 증빙 제출 시 본문 검사는 미연결(POTENTIAL_GAP 경고)입니다. 이미지에 `ai/`(파서)가 없어 설정해도 동작하지 않습니다. 본문 출처(`document_pages` DB / JSON 폴더)는 미결정 |
| PDF 파일 | 이미지에 들어간 합성 PDF만 씁니다. 업로드·외부 저장소는 없습니다 |
| frontend 의존성 | `frontend/package-lock.json`은 #61로 추가됐지만, 이 구성의 `frontend`는 아직 `npm install --no-package-lock`으로 설치합니다 (`npm ci` 전환은 후속) |
| 운영 배포 | 대상 아님. 개발 서버(uvicorn·Vite)와 로컬 전용 포트 공개만 다룹니다 |
