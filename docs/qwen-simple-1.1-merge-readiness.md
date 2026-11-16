# Qwen simple-1.1 교체 — main 병합 준비 보고

## 이번 작업의 범위

2026-11-16 사용자 최종 지시에 따라, **main의 운영 Qwen 생성기를 오늘 실험한 Qwen3:8B
simple-1.1로 연결하는 교체 작업**을 완료·검증하는 것으로 범위를 한정한다.
관련성 오류, 수치 문장 과차단 가능성, 요약 완전성은 알려진 한계로 기록한다.
프롬프트·검증기·모델 옵션 변경이나 새로운 성능 실험은 하지 않았다.

이 문서의 교체 범위 판정은 앞선
[HTTP E2E 보고서](qwen-simple-1.1-http-e2e-20261116.md)의 품질 개선을 전제로 한 병합 보류 권고와 구분한다.
이전 측정값·원본 증적은 그대로 보존한다.

**판정: 교체 범위의 로컬 검증 완료, main 대상 PR 준비 가능.**
품질 한계 개선을 이번 교체의 추가 조건으로 두지 않는다.
실제 GitHub CI는 commit/push/PR 이후 확인할 단계이며, 사용자 별도 지시 전 실제 병합은 하지 않는다.

## 현재 구현 상태

- 로컬 브랜치: `feature/ai-qwen-simple-1.1`, worktree `.worktrees/qwen-simple-1.1`.
- 로컬 검증 당시 기준 main은 `476f3c1d9237eda24bb464d6dbb2ed98261228ba`였다.
  PR 제출 전 갱신된 origin/main `8810edb61332d33165045a635812a4526f409325`를 확인했다.
  추가된 QA 승인 패널 변경 7파일은 이번 교체 파일과 겹치지 않는다. 기능 브랜치를 최신 main 위로 정렬해 제출한다.
- 운영 `build_answer_parts()` → `answer_generator_from_env()`는
  **SimpleAnswerGenerator → ExperimentOllamaBackend → 기존 로컬 연결 검증**을 구성한다.
- 실제 실행 환경에서 factory 종류·활성 상태·context 16384·출력 상한 1500·temperature 0·timeout 600초를 재확인했다.
- 앞선 실제 API E2E의 계측은 simple 생성기 3회, 문서 처리 15건,
  **구형 LocalAnswerGenerator.generate 호출 0회**다. 이번 마무리에서는 모델을 재호출하지 않았다.
- 구형 클래스와 명시적 테스트 주입 호환 코드는 남아 있지만, 운영 환경 factory는 이 생성기를 선택하지 않는다.
- 동결 계약 `b86ace6574de1d8c`와 복사한 의존 파일 10개의 LF 정규화 해시가 그대로다.
- DOCUMENT_SEARCH·Action Item v3·B0 Top5·Jev·API 데이터 구조·DB 스키마는 유지했다.

## 현재 프론트 표시 검증

브라우저/Computer Use를 다시 호출하거나 다른 브라우저 자동화로 우회하지 않았다.
기존 HTTP E2E에서 받은 **실제 응답 4건**을 현재 React 컴포넌트 `QuickTop5`에 렌더링해
검증했다. 전송 부분만 저장 응답으로 재생했고, 실제 autoSearch 응답 검증기·QuickTop5·
EvidenceAnswerPanel·InlinePdf를 사용했다. 다른 담당자의 미리 검사 및 PDF 전송 계층은 테스트용으로 격리했다.

실제 응답 fixture는 원본 결과 파일의 SHA-256과 대조했다.
실험 원본을 재생성하거나 관련성 오류를 고치지 않았다.

| 상태 | 현재 표시 | 확인 결과 |
|---|---|---|
| DS / NOT_REQUESTED | Top5 문서와 PDF 열기, AI 답변 패널 없음 | 통과 |
| EA / ANSWERED | Top5 위 AI 참고 답변·저장 request_text·요약·출처·인용 원문 | 통과 |
| EA / NO_EVIDENCE | 근거 없음 안내·Top5, 요약/근거 버튼 없음 | 통과 |
| EA 출처 | 문서 ID·버전·페이지·소제목 표시 | 실제 인용 15건과 일치 |
| EA 근거 열기 | 같은 DocRef를 PDF resolver에 전달하고 iframe의 `#page=N` 선택 | 실제 인용 15건 통과 |
| 대기 | `관련 문서를 찾는 중…` 표시 | 통과 |
| 129초 대기 후 응답 | 로딩 유지 후 정상 표시 | **가상 시계**로 검증, 새 성능 측정 아님 |
| transport timeout 오류 | `관련 문서를 불러오지 못했습니다.` 일반 오류 | 통과 |
| 패널 해제 | 진행 중 fetch AbortSignal 취소 | 통과 |

프론트 코드에는 별도 자동 요청 timeout이 없다. 장시간 응답을 기다리며, transport가 오류를
반환하면 일반 오류를 표시한다. **전용 timeout 안내·자동 재시도는 현재 동작에 없다.**
이 작업에서는 해당 UX를 변경하지 않았다.

이번 검증은 React/jsdom DOM과 콜백 연결 검증이다. 실제 브라우저의 픽셀 배치·PDF 렌더 엔진·
Vite/배포 프록시를 거친 장시간 네트워크 요청은 검증했다고 주장하지 않는다.
DOM 증적은 Git 제외 `storage/merge-ui-evidence/`의 `ds.html`, `dates.html`, `stability.html`,
`absent.html`, `loading-129s-virtual.html`, `transport-timeout-error.html`에 보관했다.
이 파일은 정적 DOM 증적이며, 동작하는 브라우저 캡처가 아니다.

## 회귀와 CI

GitHub Actions 설정 `.github/workflows/ci.yml`은 변경하지 않았다.
CI는 main 대상 PR 또는 main push에서 실행된다. 원격 기능 브랜치가 없고 변경은 로컬 미커밋 상태이므로,
**이 변경에 대한 원격 GitHub CI 완료 상태는 아직 없다.** 기존 main의 성공 이력으로 대체하지 않는다.

대신 아래 로컬 검증을 수행했다. 전체 Python 테스트는 Linux의 기존 검증 이미지에서 실행했고,
실행 중인 E2E DB·실험 DB와 분리한 일회용 테스트 DB만 사용했다. 모델 API 키는 전달하지 않았다.

| 검사 | 결과 |
|---|---|
| 기존 핵심 Python 회귀 | 직전 현재 구현 검증 305개 통과 |
| 기존 프론트 핵심 회귀 + 새 표시 검증 | **48개 통과** (기존 41 + 새 7) |
| 프론트 전체 `npm test` | **312개 통과**, 33파일 |
| `npm run typecheck` | 성공 |
| `npm run build` | 성공 |
| CI 전체 AI `pytest ai/tests` | **547개 통과, 14개 건너뜀** |
| CI 전체 backend `pytest tests/backend` | **1,044개 통과, 1개 건너뜀**, 706.98초 |
| gitleaks 8.21.2 변경 후보 파일 검사 | 비밀정보 발견 없음 |
| `git diff --check` | 성공 |

AI의 건너뛴 14개는 명시적으로 별도 RAG 실험 테스트 DB가 필요한 기존 테스트다.
현재 GitHub CI와 동일하게 해당 DB를 구성하지 않은 조건이며, 새로 skip/xfail을 추가하지 않았다.
최초 전체 AI 실행에서는 재사용 이미지에 `python-dotenv`가 없어 7개가 실패했다.
CI에 명시된 `python-dotenv==1.2.4`를 일회용 컨테이너에만 설치한 재실행에서 위 결과를 확인했다.

backend의 건너뛴 1개는 `RUN_QWEN_E2E=true`로만 실행하는 실제 Ollama smoke다.
모델 API를 호출하지 않는 CI 정책상 자동 실행하지 않았으며, 실제 모델 경로는 앞선 HTTP E2E로 확인했다.
마이그레이션 모델 대조에서 pgvector 타입 인식 경고 1건이 있었지만 해당 검사도 통과했다.

## 실제 API E2E 요약

새 실험 없이 앞선 실제 결과를 인용한다. 감사 요청마다 실제 GPT 추출·확정·B0·Jev를 거쳤다.

| 요청 | 실제 Jev | API 상태 | 자동 검색 응답 지연 |
|---|---|---|---:|
| 변경관리 기록서 | DS | 200·NOT_REQUESTED | 0.487초 |
| 변경 승인일·적용 가능일 | EA | 200·ANSWERED | 63.260초 |
| 16주차까지 Stability 함량 | EA | 200·ANSWERED | 54.742초 |
| 52주차 Stability 함량 | EA | 200·NO_EVIDENCE | 30.735초 |

Top5 15문서의 전체 저장 청크 개수·글자 수가 실제 DB와 일치했다.
반환 인용 15건 모두 Top5의 정확한 문서 ID·버전·해시·페이지·소제목·PDF 원문과 일치했다.
검증 실패 문장 및 NO_RELATED/UNVERIFIED 문서는 요약에 포함되지 않았다.
실측 API 요청에는 timeout이 없었지만, 85~129초 구간의 실제 프론트 프록시 timeout은 미검증이다.

## 변경 파일 묶음

| 영역 | 파일·변경 |
|---|---|
| 운영 연결 | `ai/rag_service/answer.py`, `backend/app/search/answer_service.py` — factory 및 전체 문서 호출 |
| API 어댑터 | `ai/rag_service/simple_answer.py` — 검증 문장·실제 출처를 기존 claims/citations로 변환 |
| 동결 생성기·의존성 | `ai/rag_focus_eval/`의 simple/v4/validator 모듈, `ai/rag_service/{document_focus,focus_checks}.py` — 원본 그대로 복사 |
| 동결 이력 | `ai/rag_focus_eval/simple/production_freeze.json` |
| 프론트 표시 | `EvidenceAnswerPanel.tsx` — 버전 표시 추가만 |
| 표시 회귀 증거 | `SimpleReplacementUI.test.tsx`, `__fixtures__/simple-http-responses.json` |
| 백엔드 회귀 | `test_simple_answer_api.py`, `test_simple_qwen_e2e.py`, 기존 factory·네트워크 차단 기대값 갱신 |
| 검증 도구 | `infra/e2e/simple_answer_snapshot_e2e.py`, `simple_final_{stack,backend,http_e2e,verify_saved,db_checks}.py` |
| 설정·문서 | `.env.example`, `.gitignore`, ADR-021 및 교체/API E2E/병합 준비 보고서 |

raw 실험 결과·모델 응답 계측 파일·로컬 venv·node_modules·빌드 산출물은 커밋 대상이 아니다.
UI 테스트 fixture는 합성 문서 기반 실제 응답의 필요한 부분만 별도 보존한 것이며 원본 실험 파일이 아니다.

## 알려진 한계 — 이번 작업에서 수정하지 않음

- 질문과 무관한 원문 사실이 요약에 남을 수 있다(예: 함량 질문에 시료 인계 60분 설명).
- 검증 보류로 요청한 수치 일부가 빠질 수 있고, ANSWERED가 완전한 답을 뜻하지 않는다.
- 단일 citation_id API를 유지하여 다중 출처 문장이 반복될 수 있다.
- 문서별 partial/보류 이유는 기존 API에서 별도 표시하지 않는다.
- 문서별 순차 호출에 따른 긴 응답·대기열·취소 후 서버 작업 지속 가능성은 기존 범위의 운영 한계다.
- 브라우저/프록시 실측, 동시 부하, 장애 주입, 복수 Action Item GPT 문장 분리는 미검증이다.

이는 simple-1.1의 알려진 한계로 인수하며 이번 교체의 정확도 개선 과제로 확장하지 않는다.

## 배포 설정과 병합 절차

기존 검색·Jev·DB 설정을 유지하고, 답변을 사용하는 환경에서 아래를 설정한다:

```dotenv
EVIDENCE_ANSWER_ENABLED=true
EVIDENCE_ANSWER_LOCAL_URL=http://127.0.0.1:11434
EVIDENCE_ANSWER_LOCAL_TIMEOUT_S=600
VITE_EVIDENCE_ANSWER=true
```

Docker backend는 URL을 `http://host.docker.internal:11434`로 설정한다.
timeout은 비우거나 600만 허용한다. 기존 120/45 등의 값을 유지하면 생성기 구성이 거부된다.
프론트 플래그는 빌드 시 적용한다. 기본 비활성 정책은 바꾸지 않았다.

로컬 검증 종료 시점에는 commit·push·PR 생성을 하지 않았다.
이후 사용자 지시로 기능 브랜치 commit/push·main 대상 PR 생성 및 실제 GitHub CI 확인을 진행한다.
위 로컬 테스트 개수는 원래 검증 기준의 결과이며, 최신 main과 결합한 원격 결과는 PR의 해당 commit CI로 확인한다.
**실제 병합은 사용자 별도 지시 전까지 실행하지 않는다.**
