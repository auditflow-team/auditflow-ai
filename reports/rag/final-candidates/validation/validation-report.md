# 개발 검증 기록 — 2026-11-13

SIMULATION / NOT FOR REGULATORY USE

## 완료된 검증

독립 Worktree `.worktrees/rag-final-candidates`, 브랜치 `experiment/rag-final-candidates`에서 실행했습니다.
기존 Action Item·검색 알고리즘 파일을 변경하지 않았습니다. 운영 기준 파일은 `git show 7542894:<path>`와 대조합니다.
E16 ce5/cerrf/exp_c/fusion/challenge_eval 모듈과 E16 테스트는 `5938dc34bbae877abd068296a6ae76908d82d100`에서 그대로 재사용했습니다.
최종 엑셀은 지정된 데이터 커밋에서 원본 바이트를 복원했으며 승인 해시와 일치합니다. 셀을 저장/보정하지 않았습니다.

최종 테스트 결과: **95 passed in 1.67s**.

```powershell
python -m pytest ai/tests/test_final_candidates.py ai/tests/test_rag_gold_v2_ce5.py tests/backend/action_items/test_extraction.py tests/backend/action_items/test_request_text.py tests/backend/action_items/test_gate.py -q -p no:cacheprovider --basetemp storage/final-dev-tests-approved-04
```

Python 3.12.10. 기존 rag-work 가상환경의 패키지를 읽기만 했으며 설치/변경하지 않았습니다.
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1, PYTHONDONTWRITEBYTECODE=1. 외부 tracing=false, OTEL_SDK_DISABLED=true,
HF_HUB_OFFLINE=1. 테스트에는 생성한 개발 Fixture만 사용했으며 DB·외부 API·모델 추론을 호출하지 않았습니다.

검증 범위: 최종 split/ID 가드, 바이트 해시 가드, Gold 필드 유입 거부, 원문 문자열만 전달,
안정 ID, 실제 운영 Scope 보정·중복 병합·부서 분리·request_text·게이트,
추출 실패/빈 항목/NULL·게이트 차단 보존, E16 RRF/CE tie rule·Top10 집합,
1차/2차 개발 통합, 스냅샷 메타데이터 수집, 추적 차단, readiness/config 차단, 출력 덮어쓰기 거부.

## 실패 이력과 수정

- 최초 15개, 이후 86개 테스트는 통과했지만 pytest 임시 폴더 ACL 때문에 2개 setup 오류가 있었습니다.
  기존 임시 폴더를 변경하지 않고 독립 Worktree의 별도 temp 경로에서 권한 승인된 실행으로 해결했습니다.
- 추가 테스트에서 subprocess mock이 원본 코드 검증에도 적용되는 테스트 격리 오류 1개가 있었습니다.
  원본 검증 테스트를 유지하고 해당 readiness 테스트의 mock 범위를 분리한 후 95개 전체 PASS.
- 테스트를 삭제하거나 skip/xfail 처리하지 않았습니다.

## 실제 실행 조건

- Docker 조회: 권한 거부. 컨테이너·볼륨·프로젝트를 변경하지 않았습니다.
- 기존 RAG 설정의 endpoint: `127.0.0.1:55434/auditflow_rag_structure`.
- DB 조회를 읽기 전용 트랜잭션·5초 연결 제한으로 시도했지만 OperationalError.
  샌드박스 밖 승인 실행에서도 동일했습니다. 연결 문자열/오류 원문은 로그에 남기지 않았습니다.
- 현재 코퍼스·PostgreSQL/pgvector 버전: UNVERIFIED. E16 기대 지문은 frozen-config/manifest에 별도 표시.
- BGE-M3 revision `5617a9f61b028005a4858fdac845db406aefb181`, reranker revision
  `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`의 로컬 snapshot 디렉터리 존재만 확인.
- nvidia-smi 조회에 ChatGPT 프로세스가 있었으나 다른 세션의 예약/사용 계획은 미확인. GPU 격리 PASS로 보지 않음.
- 실제 process tracing=false/OTEL disabled를 개발 테스트·preflight에 적용. 외부 API를 호출하지 않았음.

## 최종 실행 결과

1차 후보: NOT_GENERATED. 2차 운영 입력: NOT_GENERATED. 2차 후보: NOT_GENERATED.
최종 1회 실행 시작 영수증도 생성하지 않았습니다. 모의 후보를 실제 산출물 경로에 기록하지 않았습니다.
A6 변경 기록은 준비됐으며 A5는 미완료입니다. S7·L2에 즉시 사용할 최종 후보는 아직 없습니다.
