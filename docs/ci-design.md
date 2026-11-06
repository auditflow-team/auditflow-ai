# CI 설계 (GitHub Actions)

> 상태: **구현됨 (2026-11-06, `.github/workflows/ci.yml`)** · 담당: 최윤지
> 원격 실행 결과는 이 파일을 추가한 PR의 Actions 실행으로 확인합니다. 실행해 보지 않은 job을 통과로 적지 않습니다.

## 트리거
- `pull_request` → `main` 대상 PR
- `push` → `main` (병합 후 확인용)
- 같은 브랜치에 새 커밋이 오면 이전 실행은 취소합니다 (`concurrency`).

## Job 구성

| Job | 실행 내용 | 비고 |
|---|---|---|
| `python-ai` | Python 3.12 → `ai/requirements.txt` + `backend/requirements.txt` + 테스트용 `numpy`·`pgvector`·`psutil` → `PYTHONPATH=ai:backend pytest ai/tests` | torch·sentence-transformers는 설치하지 않습니다(테스트가 모듈 수준에서 import하지 않음). 실제 BGE-M3 추론은 CI에서 하지 않습니다. RAG 전용 test DB(`RAG_TEST_STRUCTURE_DATABASE_URL`)가 필요한 테스트는 skip되며 `-rs`로 목록이 남습니다 |
| `python-backend` | PostgreSQL 서비스 컨테이너(`pgvector/pgvector:pg16`) → `CREATE EXTENSION IF NOT EXISTS vector` → `TEST_DATABASE_URL`로 `pytest tests/backend` | 테스트 DB는 job마다 새로 만들어지고 끝나면 사라집니다. 백엔드 픽스처가 테이블을 지우고 다시 만듭니다. 인증은 job 내부 네트워크 전용 `trust` (비밀값 없음) |
| `frontend` | Node 22 → `npm install --no-package-lock` → `npm run typecheck` → `npm run build` | **재현성 제한:** `frontend/package-lock.json`이 없어(담당 유수환) 실행할 때마다 `package.json` 버전 범위 안에서 다른 버전이 설치될 수 있습니다. lockfile이 커밋되면 `npm ci`로 바꿉니다. CI가 lockfile을 만들지 않도록 `--no-package-lock`을 씁니다. `test`·`lint` 스크립트는 아직 없어 실행하지 않습니다 |
| `secret-scan` | gitleaks **CLI** v8.21.2 (릴리스 checksum 확인) → PR이면 main에 없는 커밋, main push면 push 범위를 스캔 (`--redact`) | gitleaks GitHub Action은 조직 저장소에서 라이선스 키가 필요해서 MIT 라이선스 CLI를 직접 실행합니다. 저장소 Secret은 쓰지 않습니다 |

- AI 테스트와 백엔드 테스트는 두 테스트 트리 모두 최상위 `conftest` 모듈을 가지고 있어 **서로 다른 job(프로세스)**에서 실행합니다.
- 경로 필터(변경된 영역만 실행)는 아직 적용하지 않았습니다. 모든 job이 모든 PR에서 실행됩니다.

## 원칙
- CI에서 실제 LLM API를 호출하지 않습니다. 어떤 job에도 API 키를 주지 않습니다. LLM 연동 테스트는 mock/fixture로 작성합니다.
- 비밀값을 워크플로에 쓰지 않습니다. 필요해지면 GitHub Repository Secrets로만 주입합니다(저장소 설정 변경은 관리자 확인 후).
- 스택이 바뀌면 이 문서와 `docs/architecture-decisions.md`를 함께 갱신합니다.

## 포함하지 않은 것 (후속)
| 항목 | 이유 |
|---|---|
| `tests/e2e/` | 시나리오 라벨 대조 테스트(담당 유수환). Gold holdout 질의 원문을 읽는 검사가 포함돼 있어, CI에 넣을지 담당자와 정한 뒤 추가 |
| RAG 전용 test DB 테스트 (`ai/tests` 중 `RAG_TEST_STRUCTURE_DATABASE_URL`이 필요한 테스트) | 109건 시드와 전용 DB 이름(`auditflow_rag_test_structure`)이 필요. CI에서 준비할지 별도 결정 |
| frontend `npm ci`, lint, 단위 테스트 | lockfile·lint 설정·테스트 스크립트가 아직 없음 (유수환) |
| Python 린트 | 팀 공통 린트 설정이 아직 없음 |
| 필수 상태 체크 지정 | 현재 저장소는 Private + 무료 플랜이라 브랜치 보호를 사용할 수 없습니다 (README / 관리자 메모 참고) |
