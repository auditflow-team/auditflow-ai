# STEP 3 실행 전 개발 검증

2026-11-13. 생성한 개발 Fixture만 사용. 최종 질문/Gold 라벨을 테스트·튜닝에 사용하지 않음.

```text
python -m pytest ai/tests/test_final_candidates.py -q -p no:cacheprovider --basetemp storage/step3-dev-fixtures-01
24 passed in 1.45s
```

확인 범위: 원문 경계·Gold 필드 거부, 기존 운영 Scope/중복/부서/request_text/게이트,
정확히 1개 성공 조건, 0개/복수/BLOCKING/NULL 실패, 원문 해시·공통 고정 ID,
모델 파싱 실패의 단일 시도, API 전체 장애 이후 NOT_EXECUTED 구분,
snapshot/usage 메타데이터, readiness·추적 차단·배타적 출력, 기존 코드 커밋 대조.

원문 분리: 승인 엑셀의 첫 두 열 query_id/query만 읽었고, 원본 순서는 G061..G110 정확히 50개.
원문 앞뒤 공백 차이 0개, 원문 수정 없음. Gold label/Scope/answer/evidence를 읽는 평가 로더를
2차 분리에 사용하지 않음. 원문과 해시만 비교하며 내용을 콘솔에 출력하지 않음.

실제 OpenAI SDK 래퍼 생성·retry=0 속성 확인(생성 호출 없음), GET 모델 조회 PASS.
키 값은 출력하지 않았고 환경 파일을 커밋하지 않음. 비용/추적 설정은 step3-api-preflight.json에 기록.
기존 primary-candidates.json 해시는 `05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58`로 유지.

STEP 3는 GPU/코퍼스/DB를 사용하지 않는 외부 추출이므로 extract readiness는 원문·보안·개발 검증·등록만 요구.
1차/2차 검색의 GPU/코퍼스 검증 조건은 그대로 유지함.
