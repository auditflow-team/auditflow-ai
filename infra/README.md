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

## 검증 상태 (2026-11-06)
- `docker compose ... config --quiet` 통과, 필수 변수가 비면 실행 거부 확인
- `docker compose ... build migrate`로 backend 이미지 빌드 성공
- **`up`(실제 기동)은 아직 실행하지 않았습니다.** migrate·backend·frontend가 실제로 뜨는지는 기동 승인 후 확인합니다.

## 현재 한계

| 항목 | 상태 |
|---|---|
| **검색 API** | `POST /api/v1/search` 라우터는 **아직 `backend/app/main.py`에 등록되지 않아** 이 구성에서 제공되지 않습니다 (PR #55, ACL·ML 실행 환경 합의 대기) |
| AI 서비스 컨테이너 | **넣지 않았습니다.** ML 실행 환경(backend 내장 / 별도 서비스 / 임베딩만 분리)을 ADR-010에서 정한 뒤 추가합니다. backend 이미지에는 `ai/`를 넣지 않았습니다 |
| PDF 본문 검사 연결 | `PARSED_PAGES_DIR`를 설정하지 않아 증빙 제출 시 본문 검사는 미연결(POTENTIAL_GAP 경고)입니다 |
| frontend 의존성 | `frontend/package-lock.json`이 없어(담당 유수환) **설치가 재현되지 않습니다.** `--no-package-lock`으로 lockfile을 만들지 않습니다 |
| 운영 배포 | 대상 아님. 개발 서버(uvicorn·Vite)와 로컬 전용 포트 공개만 다룹니다 |
