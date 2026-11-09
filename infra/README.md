# infra — 로컬 개발용 Docker Compose (담당: 최윤지)

PostgreSQL(+pgvector) · FastAPI backend · React(Vite) 개발 서버를 한 번에 띄우는 **로컬 개발용** 구성입니다.
SIMULATION / NOT FOR REGULATORY USE — 합성 데이터 시뮬레이션용이며 운영 배포 구성이 아닙니다.

## 구성

| 서비스 | 이미지 | 역할 | 호스트 포트 (127.0.0.1) |
|---|---|---|---|
| `db` | `pgvector/pgvector:pg16` | 앱 DB. 처음 초기화할 때 `db/init/01-extensions.sql`로 `CREATE EXTENSION vector` | `POSTGRES_PORT` (기본 55440) |
| `migrate` | `auditflow-dev-backend` (`backend.Dockerfile`) | `alembic upgrade head` 한 번 실행 후 종료 | — |
| `scheduler` | `auditflow-dev-backend` | 기존 Runner CLI, DB 모드 T-30/T-10 알림 | — |
| `backend` | `auditflow-dev-backend` | `uvicorn app.main:app` | `BACKEND_PORT` (기본 8000), `FRONTEND_PORT` (기본 5173, 아래 참고) |
| `frontend` | `node:22-alpine` | `npm install` 후 `npm run dev` (Vite) | backend의 `FRONTEND_PORT`로 공개 |

**실행 순서:** `db`가 healthy → `migrate`가 성공 종료 → `backend` 시작·healthy(`/api/v1/health`) → `frontend` 시작.
`scheduler`도 `migrate` 성공 후 독립적으로 시작합니다. backend HTTP 서버가 시작될 때까지 기다리지 않습니다.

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

## Scheduler 자동 실행

일반 `up --build`에 `scheduler`가 포함됩니다. backend와 같은 이미지를 재사용하고 공통 `DATABASE_URL`·`PYTHONUTF8`만 전달합니다.
검색 환경변수, 모델 캐시·문서 볼륨, 공개 포트는 연결하지 않습니다. 기존 CLI를 별도 프로세스로 실행하며 FastAPI 내부에서는 시작하지 않습니다.

```bash
# 아래 명령은 설정된 앱 DB를 사용하는 시연/개발 스택의 운영 명령입니다. 격리 검증은 다음 절을 사용하세요.
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d --build
docker compose -f infra/docker-compose.yml --env-file infra/.env logs --tail=100 -f scheduler
docker compose -f infra/docker-compose.yml --env-file infra/.env restart scheduler
docker compose -f infra/docker-compose.yml --env-file infra/.env stop scheduler
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d scheduler
```

- 명령: `python -m app.scheduler.runner --mode db --interval-seconds 60`. 시작 직후 첫 tick, 이후 60초 간격입니다.
- `restart: unless-stopped`: 비정상 종료를 Docker가 재시작합니다. 수동 `stop`은 중지 상태를 유지하며 `up -d scheduler`로 다시 시작합니다.
- `init: true`로 신호를 전달하고 SIGTERM 시 기존 Runner가 실행 중인 tick 종료를 기다립니다. 30초를 넘기면 Docker가 강제 종료할 수 있습니다.
  DB 호출이 막히면 정상 종료가 지연될 수 있으므로 강제 종료가 전혀 없다고 보장하지 않습니다.
- 로그는 `DB tick: sent=... already_sent=... superseded=... failed=...`, DB 오류·잠금 skip으로 확인합니다.
  `json-file` 로그는 파일당 10 MB, 최대 3개로 순환합니다. 컨테이너 Running이나 API `/health`만으로 tick 성공을 판단하지 마세요.
  DB 오류는 프로세스를 종료하지 않고 다음 tick에 재시도하므로 재시작 정책만으로 DB 장애를 탐지하지 못합니다.
- 기존 advisory lock과 Audit Trail 중복 억제를 그대로 사용합니다. 같은 DB/lock 경로를 쓰는 writer 사이의 억제이며 **exactly-once는 보장하지 않습니다.**
- migration은 시작 시 의존성입니다. DB가 나중에 재시작돼도 migration 의존성이 계속 감시하는 것은 아닙니다.
  Runner는 기존 `pool_pre_ping`과 다음 tick 재시도로 재연결을 시도합니다.

### 개발·RAG DB를 사용하지 않는 격리 검증

저장소 루트에서 아래를 실행합니다. 기존 backend 이미지 태그를 덮어쓰지 않고 전용 태그로 같은 Dockerfile을 빌드합니다.
호스트 Python은 표준 라이브러리만 필요하며 테스트 패키지는 backend 이미지에 들어 있습니다.

```bash
docker build -f infra/backend.Dockerfile -t auditflow-scheduler-compose-check:local .
python infra/e2e/scheduler_compose_e2e.py --image auditflow-scheduler-compose-check:local --regression
```

스크립트는 `infra/.env`·루트 `.env`를 읽지 않고 임시 자격증명과 무작위 `auditflow-scheduler-check-*` 프로젝트를 만듭니다.
원본 Compose 설정을 검사한 뒤 `db`·`migrate`·`scheduler`만 복사해 전용 이미지 태그·새 네트워크·새 `pgdata`로 실행합니다.
테스트 DB의 호스트 포트도 공개하지 않습니다. 기존 프로젝트와 이름이 겹치면 실행을 거부합니다.
검색·frontend·backend HTTP 서비스는 시작하지 않으며, 이미지 코드가 현재 worktree와 다르면 검증 전에 거부합니다.

검증 항목: Compose 환경/의존성, migration 성공 시각 → Runner 자동 시작, 실제 60초 tick의 T-30/T-10 생성,
명시적 재시작·SIGKILL 후 자동 재시작과 중복 억제, SIGTERM 종료 코드 0, 선택적 Scheduler/Backend 전체 회귀입니다.
시연용 시드 대신 새 테스트 DB에 합성 fixture만 넣고, 회귀 테스트 전 Scheduler를 중지합니다.
성공·실패 모두 이 스크립트가 생성한 프로젝트만 `down --volumes`로 정리합니다. 제공한 이미지 태그는 삭제하지 않습니다.
프로세스를 강제 종료해 cleanup이 실행되지 못한 경우에는 출력된 **그 테스트 프로젝트만** 확인 후 정리해야 합니다.

실측 결과 (2026-11-09, Windows 11 + Docker Desktop, 기준 main `3487fb7` + 이 변경, 전용 이미지·새 테스트 DB):
위 검증 항목 전부 PASS, Scheduler 회귀 `59 passed in 29.01s`, Backend 전체 `678 passed, 1 warning in 437.56s`
(경고: `test_migrations.py`에서 기존 SQLAlchemy `vector` 타입 미인식 SAWarning). 실행 후 테스트 프로젝트 정리 확인.

브라우저 알림 E2E와 실제 시연 DB 적용은 이 검증에 포함하지 않습니다. 별도 승인 후 진행합니다.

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

## 검색 런타임 (backend 컨테이너)

`backend/app/search/runtime.py`(PR #83)가 컨테이너 안에서 동작하도록 이미지와 설정을 갖췄습니다. **검색 라우터는 아직 `app.main`에 등록되지 않아 `/api/v1/search`는 열리지 않습니다.**

| 항목 | 내용 |
|---|---|
| 코드 | `ai/`(테스트 제외)를 `/app/ai`에 복사 — `backend/app/search/__init__.py`가 import 경로에 넣는 위치 |
| 패키지 | `infra/requirements-search.txt` (PR #73·#83 CPU 검증 버전으로 고정): `torch==2.11.0`(PyTorch CPU 인덱스, `+cpu`), `transformers==5.22.1`, `sentence-transformers==5.7.0`, `numpy==2.5.4`, `pymupdf==2.1`, `huggingface_hub==2.4.0`, `tokenizers==0.23.3`, `safetensors==0.8.0`, `pgvector==0.5.1`. torch를 먼저 CPU 인덱스에서 설치해 CUDA 빌드가 들어오지 않게 함 |
| 모델 가중치 | **이미지·Git에 넣지 않습니다.** 호스트 Hugging Face hub 캐시(`models--BAAI--bge-m3`, revision `5617a9f6…`)를 `/models/hf`에 **읽기 전용**으로 마운트하고 `HF_HUB_CACHE=/models/hf`, `HF_HUB_OFFLINE=1`로 오프라인 로드. 호스트 경로는 `infra/.env`의 `SEARCH_MODEL_CACHE_DIR` (기본 `../hf_cache` = 저장소 최상위 `hf_cache/`) |
| 코퍼스 설정 | `SEARCH_CORPUS_MODEL_TAG`(기본: STEP 1 structure 코퍼스 저장 태그 `…:a294c9f1611c0820`), `SEARCH_CORPUS_CHUNKER_VERSION`(기본 `structure-v1-800`). 실행 중 CPU 인코더 태그(`…:dee1435dec11f33f`)가 아니라 **저장된 태그**입니다 (PR #73·#75) |
| 실패 시 | 캐시가 없거나 비어 있음, 설정 누락, 인코더-코퍼스 비호환 → **검색만** 503 `SEARCH_NOT_CONFIGURED`. 다른 API는 영향 없음 |
| 이미지 크기 | 347 MB → **2.37 GB** (torch·transformers 등) |

### 확인 방법 (DB를 띄우지 않음)

```bash
docker compose -f infra/docker-compose.yml --env-file infra/.env build migrate
# 일회용 backend 컨테이너에서 모델 로드 + 질의 1건 (db·migrate 미기동, DB 접속 없음)
docker compose -f infra/docker-compose.yml --env-file infra/.env run --rm --no-deps -T backend python -c "
import sys; sys.path.insert(0, '/app/backend'); import app.search.runtime as rt
p = rt.build_search_runtime(); v = p.encoder.encode_query('변경 승인 기록')
print(p.encoder.spec.device, p.encoder.spec.revision, v.shape)"
docker network rm auditflow-dev_default   # run이 만든 네트워크 정리
```

### 측정 (2026-11-06, Windows 11 + Docker Desktop, 컨테이너 22 vCPU·메모리 제한 없음, 각 1회)

| 항목 | 결과 |
|---|---|
| 필수 모듈 import (`app.search.runtime`, `rag_service.*`, `pdf_parser`) | 성공, 0.35초. torch `2.11.0+cpu`, CUDA 없음, torch 스레드 11 |
| 런타임 생성 = BGE-M3 로드 (읽기 전용 캐시, 오프라인) | **8.53초 / 8.57초** (빌드 직후 첫 실행 / 두 번째 실행) |
| 메모리 (프로세스 최대 RSS) | 모델 로드 전 274 MB → 로드 후 **1,999 MB** → 코퍼스 1,393청크 + 페이지 캐시 적재 후 **2,219 MB** |
| 질의 1건 임베딩 | 51–65 ms |
| 실험 DB(읽기 전용, `host.docker.internal`)로 컨테이너 안 실제 검색 | Gold dev 30문항 `val-1` Top 5 **30/30 오프라인과 동일**, 모든 hit에 DocRef·page·snippet. `demo-limited` 제한·내부 문서 0건(27/30, ACL로 인한 기존과 같은 차이). 미등록 사용자 403. 첫 검색 5.2초(코퍼스 적재 + 호환성 probe), 이후 p50 218 ms / p95 353 ms (처음 나온 PDF 파싱 포함) |

- **진짜 cold start는 미측정**입니다. 위 "첫 실행"은 빌드 직후이며 호스트·Docker VM 파일 캐시가 데워져 있었을 수 있습니다 (재부팅 직후 첫 로드는 재지 않음).
- **개발 DB(`auditflow-dev_pgdata`)로는 확인하지 않았습니다.** 개발 DB에는 아직 청크·Action Item이 없고(적재 전), 이번 작업에서 DB를 기동·마이그레이션하지 않았습니다. 컨테이너 안 코퍼스·호환성·페이지 경로는 STEP 1 실험 DB를 읽기 전용으로 연결해 확인했습니다.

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
| **검색 API** | 검색 런타임은 이미지에서 동작하지만 `POST /api/v1/search` 라우터는 **아직 `backend/app/main.py`에 등록되지 않아** 제공되지 않습니다. 개발 DB에 문서·청크·Action Item도 아직 없습니다 |
| AI 서비스 컨테이너 | **넣지 않았습니다.** 질의 인코더는 backend 프로세스 안에서 CPU로 실행합니다 (ADR-011 초안의 대안 A, 임시. 권고안은 별도 AI 컨테이너). backend 메모리가 약 2 GB 늘어납니다 |
| PDF 본문 검사 연결 | `PARSED_PAGES_DIR`를 설정하지 않아 증빙 제출 시 본문 검사는 미연결(POTENTIAL_GAP 경고)입니다. 검색의 페이지는 임시 Page Source(`ai/rag_service/pages.py`, PDF를 메모리에서 파싱)를 씁니다. 본문 최종 출처(`document_pages` DB)는 미결정 |
| PDF 파일 | 이미지에 들어간 합성 PDF만 씁니다. 업로드·외부 저장소는 없습니다 |
| frontend 의존성 | `frontend/package-lock.json`은 #61로 추가됐지만, 이 구성의 `frontend`는 아직 `npm install --no-package-lock`으로 설치합니다 (`npm ci` 전환은 후속) |
| 운영 배포 | 대상 아님. 개발 서버(uvicorn·Vite)와 로컬 전용 포트 공개만 다룹니다 |
