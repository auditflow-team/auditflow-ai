# CI 설계안 (GitHub Actions)

> 상태: **설계만 작성**. 아직 실행 가능한 코드와 테스트가 없으므로 `.github/workflows/` 파일은 만들지 않았습니다.
> 각 영역에 첫 테스트가 생기면 이 설계에 따라 워크플로우를 추가합니다.

## 트리거
- `pull_request` → `main` 대상 PR
- `push` → `main` (병합 후 확인용)

## Job 구성 (변경된 경로만 실행)

| Job | 실행 조건(paths) | 단계 |
|---|---|---|
| `python` | `backend/**`, `ai/**`, `tests/**` | Python 설치 → 의존성 설치 → 린트 → `pytest` |
| `frontend` | `frontend/**` | Node.js 설치 → `npm ci` → 린트 → 타입 체크 → 테스트 → 빌드 |
| `secret-scan` | 모든 PR | 비밀정보 스캔 (예: gitleaks) |

## 원칙
- CI에서 실제 LLM API를 호출하지 않습니다. LLM 연동 테스트는 mock/fixture로 작성합니다.
- CI에 필요한 비밀값은 GitHub Repository Secrets로만 주입합니다.
- 실행 명령은 검토 중인 스택(FastAPI·pytest / React·Vite)을 기준으로, 각 영역에 실제 테스트가 생긴 뒤 확정합니다.
- pgvector가 필요한 테스트는 PostgreSQL 서비스 컨테이너로 실행하는 방안을 검토합니다.
- 스택이 바뀌면 이 문서와 `docs/architecture-decisions.md`를 함께 갱신합니다.

## 필수 상태 체크
브랜치 보호(또는 Ruleset)를 사용할 수 있게 되면 위 Job들을 `main` 병합의 필수 체크로 지정합니다.
현재 저장소는 Private + 무료 플랜이라 브랜치 보호를 사용할 수 없습니다. (README / 관리자 메모 참고)
