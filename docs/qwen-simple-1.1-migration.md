# Qwen simple-1.1 운영 EA 교체 — 2026-11-16

SIMULATION / NOT FOR REGULATORY USE

## 기준 및 조사 결과

- 작업 브랜치: `feature/ai-qwen-simple-1.1`
- worktree: `C:\Users\Admin\auditflow-ai\.worktrees\qwen-simple-1.1`
- `git fetch origin main` 후 기준: `476f3c1d9237eda24bb464d6dbb2ed98261228ba` (main-review와 동일).
- 실험 참조: `auditflow-qwen`, `exp/focus-v4`, `bbeeab1b69521d5f5cb27acb8cd7b2bc0df15fd5`.
- 실험 소스·결과 파일은 읽기만 수행. main 직접 수정·commit·push·PR·merge 없음.

기존 호출은 `app.api.search.search_answer` → `AnswerService.answer` → 기존
`SearchService.search_with_context`(ACL·Action Item 상태·Scope·B0 Top5) → Jev →
`extract_evidence`(최대 8개 청크, 문서당 최대 3개) → 기존 `LocalAnswerGenerator.generate`였다.
자동 검색은 `EvidenceService.run`이 저장된 `action_items.request_text`를 `SearchQuery.query_text`로 전달한다.
직접 `/search/answer`는 기존 계약대로 클라이언트 `query_text`를 사용한다.

simple-1.1은 답변 한 건을 만드는 생성기가 아니다. 정확한 Top5 DocRef의 저장 청크 **전체**를
`build_sections` → `build_lines`로 복원해 문서당 한 번 호출한다. `index_text`·검색 snippet·
재검색 청크 일부는 모델 입력으로 쓰지 않는다. PDF 원문은 기존 `runtime.page_source(ref)`에서 가져온다.

## 구현과 API 호환성

- `answer_generator_from_env`의 운영 factory는 `SimpleAnswerGenerator` + 실험
  `ExperimentOllamaBackend`만 생성한다. 기존 EA 프롬프트·생성기는 이 factory에서 호출되지 않는다.
- `AnswerService`는 새 생성기에 retriever의 전체 저장 청크·기존 Scope·ACL·Top5를 전달한다.
  기존 검색·Jev·Action Item v3·감사 이벤트의 순서와 횟수는 그대로다.
- 기존 `LocalAnswerGenerator` 및 청크형 주입 인터페이스는 기존 테스트/명시적 의존성 주입의
  호환을 위해 남아 있다. 운영 환경 구성은 이 경로를 선택하지 않는다.
- 원본 실험 모듈 10개를 수정 없이 가져왔다. LF 정규화 SHA-256은
  `ai/rag_focus_eval/simple/production_freeze.json`에 기록했고 테스트로 확인한다.
- 계약 지문: **`b86ace6574de1d8c`**, 프롬프트 `document-focus-simple-1`,
  검증기 `focus-validator-simple-1.1`.
- Qwen: `qwen3:8b`, `temperature=0`, `num_ctx=16384`, `num_predict=1500`,
  `think=false`, 순차 실행, 호출 timeout 600초. 임의 옵션 변경 없음.
- 로컬 허용 호스트·실제 연결 IP·로컬 gguf 모델 확인·프록시/리다이렉트 차단은
  기존 `OllamaBackend` 그대로 사용한다. 외부 문서 전송 스위치를 열지 않는다.
- `NO_RELATED`·`UNVERIFIED`는 요약/출처를 반환하지 않는다. 실패 문장만 보류하는
  simple-1.1의 부분 표시 규칙을 그대로 따른다. 일부 모델 오류가 있어도 다른 검증 문장은 유지한다.
- 검증된 문장 → 기존 `claims`, 실제 문서 ID·버전·SHA·소제목·페이지 → 기존 `citations`.
  quote는 근거 줄을 이어 만든 문자열이 아니라 **해당 파서 페이지의 연속 원문 구간**이다.
  여러 줄을 포함하면 그 사이 원문도 함께 포함한다. 같은 페이지 객체를 검증과 변환에 재사용한다.
- 기존 Claim은 citation_id 하나만 허용한다. 다중 출처 문장은 **출처마다 같은 문장을 반복**해
  모든 페이지 링크를 보존한다. API 필드 추가·삭제·타입 변경은 없다.
- 요약이 하나라도 있으면 `ANSWERED`, 전부 관련 없음/검증 실패면 `NO_EVIDENCE`,
  표시할 문장 없이 호출 불가 문서가 있으면 `UNAVAILABLE`.
- Top5 hits는 관련 없는 문서도 기존 검색 결과 그대로 유지한다. 제외 대상은 요약이다.
- 프론트의 기존 문장·인용·PDF 열기 구조를 유지하고 출처 행에 버전 표시만 추가했다.
- DB 스키마·감사 이벤트 payload 구조 변경 없음. `answer_prompt_version`은 새 프롬프트 버전을 기록한다.

## 변경 파일

| 구분 | 파일 |
|---|---|
| 운영 연결 | `ai/rag_service/answer.py`, `backend/app/search/answer_service.py` |
| 응답 어댑터 | `ai/rag_service/simple_answer.py` |
| 동결 실험 코드 | `ai/rag_service/document_focus.py`, `ai/rag_service/focus_checks.py`, `ai/rag_focus_eval/{__init__,validator_v3s,validator_v3x}.py`, `ai/rag_focus_eval/v4/{__init__,focus_v4,backends_v4}.py`, `ai/rag_focus_eval/simple/{__init__,focus_simple}.py` |
| 동결 이력 | `ai/rag_focus_eval/simple/production_freeze.json` |
| 출처 표시 | `frontend/src/features/search/EvidenceAnswerPanel.tsx` |
| 설정 | `.env.example`, `.gitignore` (로컬 테스트 venv 제외) |
| 새 테스트 | `tests/backend/search/test_simple_answer_api.py`, `test_simple_qwen_e2e.py` |
| 재실행 도구 | `infra/e2e/simple_answer_snapshot_e2e.py` |
| 기존 테스트 갱신 | `ai/tests/test_rag_service_local_backend.py`, `tests/backend/search/test_search_answer_api.py` |

factory 검사는 새 생성기·옵션·600초 고정을 확인하도록 변경했다. 네트워크 차단 테스트는
Windows asyncio 자체의 socketpair까지 차단하지 않도록 모델 HTTP 연결과 create_connection을 차단한다.
기존 테스트를 삭제하거나 실패를 skip/xfail로 감추지 않았다.

## 실제 검증

- 단위/API/자동 검색/B0/로컬 백엔드 회귀: **305 passed**, 47.36초.
- 프론트 검색 답변·자동 검색: **41 passed**, `npm run typecheck` 성공.
- 실제 Qwen EA API smoke: **1 passed**, 15.71초. 실제 SearchService/B0와 실제 생성기 사용.
  Action Item 저장소·ACL·Jev·dense query encoder는 격리 fixture다. 외부 GPT·DB 호출 없음.
- userflow snapshot 실제 Qwen 재실행: 요청 2건, Top5 10문서. **10/10 프롬프트 해시가 동결값과 동일**.
  반환된 25개 인용 모두 정확한 Top5 DocRef와 해당 페이지 원문에 존재함을 assert했다.
  - A-23 (`G012#1`): 5문서 SUMMARY, 출처별 claim 19개, 모델 호출 지연 합 129,163.2ms.
  - A-52 (`G039#1`): 4문서 SUMMARY, 1문서 UNVERIFIED, 출처별 claim 6개, 지연 합 84,636.0ms.
  - 모델 manifest digest: `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`.
- 새 테스트는 잘못된 날짜/속성 연결, 다른 Lot의 값에 요청 Lot 오귀속, 잘못된 줄 번호,
  PDF 페이지 원문 불일치, 문서 버전 불일치, Scope/ACL 제외, 부분 실패, 다중 페이지 출처를 검사한다.
- 초기 실패 이력: factory 구버전 기대값 3개·Windows 내부 소켓 차단 1개를 위와 같이 수정.
  추가 runtime 테스트의 임시 폴더 권한 오류 8개는 권한 있는 실행으로 재검사하여 **19 passed**.
  기본 샌드박스 npm 설치의 spawn EPERM도 권한 있는 설치/실행으로 해결했다.

## 실행 방법

기존 검색 런타임·DB·문서 저장소 설정을 유지하고, 새 worktree에서 백엔드/프론트를 실행한다.
`.env`를 자동 수정하거나 비밀 값을 복사하지 않았다.

```dotenv
EVIDENCE_ANSWER_ENABLED=true
EVIDENCE_ANSWER_LOCAL_URL=http://127.0.0.1:11434
EVIDENCE_ANSWER_LOCAL_TIMEOUT_S=600
VITE_EVIDENCE_ANSWER=true
```

Ollama는 `qwen3:8b`를 로컬에 설치해야 한다. Docker 백엔드에서는 기존 허용 주소
`http://host.docker.internal:11434`를 쓴다. 기존 timeout 값(예: 120 또는 45)은 동결 설정과
달라 생성기를 구성하지 않으므로 **600으로 변경하거나 비워야 한다**.
프론트 변수는 빌드 시 적용한다. 기존 Jev 활성화·외부 질문 전송 정책 설정은 그대로 유지한다.

PowerShell (worktree 루트):

```powershell
$env:PYTHONPATH = 'ai;backend'
$env:RUN_QWEN_E2E = 'true'
.venv312\Scripts\python.exe -m pytest tests/backend/search/test_simple_qwen_e2e.py -q -p no:cacheprovider
.venv312\Scripts\python.exe infra/e2e/simple_answer_snapshot_e2e.py --data C:\Users\Admin\auditflow-userflow\storage\rag\userflow --items A-23 A-52 --out storage/simple-replay-new.json
```

재실행 도구는 출력 덮어쓰기를 거부한다. 이번 결과는 새 worktree의
`storage/simple-replay-20261116.json`에만 저장했다 (Git 제외).

## 남은 위험과 범위

- 문장 검증은 결정적 휴리스틱이다. 날짜·수치·Lot·라벨 오류 반례를 검사하지만 모든 의미 오류나
  질문 관련성을 증명하지 않는다. 원문 확인이 필요하다. 새 어댑터에서 검증기를 완화하지 않았다.
- 단일 citation_id 계약 유지로 다중 출처 문장이 화면/grounded_answer에서 반복될 수 있다.
  문장 하나에 여러 출처를 표시하는 API 확장은 별도 계약 합의가 필요하다.
- 문서별 상태·보류 이유는 내부 meta에만 남는다. 기존 API는 일부 요약이 보류됐다는 상태를 따로
  노출하지 않는다. 문서 원문 링크는 기존 Top5에서 계속 열 수 있다.
- 문서당 순차 호출이라 5문서 응답은 길어질 수 있다. 실제 두 요청의 모델 지연 합은 약 129초/85초였다.
  프록시·서버 timeout과 동시 요청 대기는 배포 환경에서 확인해야 한다. context 초과/잘린 출력은 보류한다.
- PostgreSQL 실제 감사 이벤트 저장·실제 BGE-M3·외부 GPT Action Item/Jev·브라우저까지 연결한
  전체 운영 E2E는 이번에 실행하지 않았다. 기존 DB/실험 환경을 변경하지 않았다.
- 제공된 실험에서 GPT/Qwen의 성능 비교를 다시 계산하거나 의미 품질을 새로 수동 채점하지 않았다.

최종 회귀 명령 (Windows 임시 폴더 권한이 있는 터미널):

```powershell
$env:PYTHONPATH = 'ai;backend'
.venv312\Scripts\python.exe -m pytest tests/backend/search/test_simple_answer_api.py tests/backend/search/test_search_answer_api.py tests/backend/search/test_search_api.py tests/backend/search/test_action_item_auto_search_api.py tests/backend/search/test_search_runtime.py ai/tests/test_rag_service_evidence_answer.py ai/tests/test_rag_service_local_backend.py -q -p no:cacheprovider --basetemp storage/pytest-regression-new
```
