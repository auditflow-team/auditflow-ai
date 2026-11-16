# Qwen simple-1.1 실제 HTTP E2E 검증 — 2026-11-16

## 결론

**실제 API 연결 E2E는 성공했다. 요약 관련성 품질은 일부 실패하여 무조건적인 main 병합 가능 판정은 보류한다.**

실제 감사 요청 → GPT Action Item v3 → 확정·배정 → B0 Top5 → 실제 Jev →
Qwen3:8B simple-1.1 → 최종 HTTP 응답까지 확인했다. 강제 라우팅·Mock·프롬프트 변경은 없었다.
브라우저·Computer Use·브라우저 우회 도구는 이번 검증에서 호출하지 않았다.

## 실행 환경과 보존

- 브랜치: `feature/ai-qwen-simple-1.1`, 기준 HEAD `476f3c1`.
- API: `http://127.0.0.1:8156`, 기존 격리 PostgreSQL 복제 DB 및 실행 스택을 그대로 사용했다.
- 새 감사 요청/Action Item/감사 기록만 격리 DB에 추가했다. 기존 기록은 삭제·갱신하지 않았다.
- 원본 `auditflow-quf-db-1`·`auditflow-quf-backend-1`은 종료 상태를 유지했다.
  격리 DB·백엔드는 실행 상태를 유지했다. main 수정·commit·merge 없음.
- 실험 원본은 변경하지 않았다. 가져온 동결 파일 10개의 LF 정규화 SHA-256이 manifest와 일치한다.
- GPT: `gpt-5.4-mini`, 추출 프롬프트 `action-item-extraction/v3`.
- request_text 처리 이력: `request-text/v3-gpt-split-rule-v1.1`. 모두 단일 Action Item이므로
  추가 GPT 분리 호출은 0회, fallback은 없었다. **복수 Action Item의 GPT 문장 분리는 이번에 미검증**이다.
- Jev: 실제 `jev-1.14.0` 응답 4회. 모두 `route_source=jev`, fallback/disabled 없음.
- Qwen: `qwen3:8b@sha256:500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`.
- simple 계약: `b86ace6574de1d8c`. context 16384, 출력 상한 1500, temperature 0,
  think false, 문서별 순차 호출, 모델 호출 timeout 600초.

## 실제 요청과 단계별 결과

요청 본문은 아래 문장 그대로 `POST /api/v1/audit-requests`로 등록했다.
생성된 request_text·범위·라우팅 결과는 수정하지 않았다. 빈 Scope만 기존 확정 API의
`unrestricted_scope_fields`로 명시하여 확정했다.

1. **DS**: `CHG-2507 원자재 RM-17 공급처·규격 변경의 변경관리 기록서 가져와`
2. **날짜 EA**: `CHG-2507 변경 승인일과 현장 적용 가능일은 각각 언제인가요?`
3. **Stability EA**: `L-2507 Stability 16주차까지 시점별 함량 결과 값을 알려줘`
4. **근거 없음 EA**: `L-2507 Stability 시험의 52주차 함량 결과 값은 얼마인가요?`

| 요청 | GPT 등록/추출 | 확정·배정 | B0 `/search` | 실제 Jev | `/auto-search` 최종 응답 | 자동 검색 지연 |
|---|---|---|---|---|---|---:|
| DS / A-127 | 201·OK, 2.421초 | 200·ASSIGNED, 0.065초 | 200·Top5, 15.600초(첫 적재) | DS, 0.199초 | 200·NOT_REQUESTED | **0.487초** |
| 날짜 / A-128 | 201·OK, 1.099초 | 200·ASSIGNED, 0.027초 | 200·Top5, 0.420초 | EA, 0.199초 | 200·ANSWERED, claim/인용 11건 | **63.260초** |
| Stability / A-129 | 201·OK, 1.444초 | 200·ASSIGNED, 0.022초 | 200·Top5, 0.566초 | EA, 0.219초 | 200·ANSWERED, claim/인용 4건 | **54.742초** |
| 52주차 / A-130 | 201·OK, 2.077초 | 200·ASSIGNED, 0.039초 | 200·Top5, 0.319초 | EA, 0.223초 | 200·NO_EVIDENCE, claim/인용 0건 | **30.735초** |

자동 검색은 `POST /api/v1/action-items/{id}/auto-search`로 호출했다. 본문에는 감사 세션 ID만 전달했고,
서버에 저장된 request_text가 검색어로 쓰였음을 API·DB·검색 감사 이벤트에서 확인했다.
모든 자동 검색 Top5는 같은 요청의 `/search` Top5와 정확히 동일했다.

각 Action Item ID:

- A-127: `13657d0d-1f2b-408c-9033-359ce4856e31`
- A-128: `d38f7e65-9de2-4e4e-9204-0753ed6a2f88`
- A-129: `dc6b58d2-4371-4405-a54d-1b830da4ab6e`
- A-130: `4ecdbe13-9fa7-48ed-af73-caac7d68e44f`

## Top5 전체 본문·문서별 결과

실제 DB의 정확한 DocRef·임베딩 태그·청커 버전에 해당하는 전체 청크 개수 및 text 글자 수를
읽기 전용 SQL로 계산했다. 모델 서비스로 전달된 개수·글자 수와 **15문서 모두 일치**했다.
검색 snippet이나 재검색된 일부 청크만 전달한 것이 아니다.

| 요청 | 문서 | 전체 청크 수 | 내부 결과 | API 반환 |
|---|---|---:|---|---|
| 날짜 | DOC-021 | 13 | SUMMARY | 검증 문장 2개 |
| 날짜 | DOC-023 | 12 | SUMMARY | 검증 문장 2개 |
| 날짜 | DOC-022 | 12 | SUMMARY | 검증 문장 2개 |
| 날짜 | DOC-033 | 12 | SUMMARY·partial | 1개 반환, 1개 보류 |
| 날짜 | DOC-029 | 12 | SUMMARY·partial | 2개 반환, 2개 보류 |
| Stability | DOC-064 | 13 | SUMMARY·partial | 1개 반환, 2개 보류 |
| Stability | DOC-068 | 13 | NO_RELATED | 요약·인용 제외 |
| Stability | DOC-057 | 13 | SUMMARY·partial | 1개 반환, 2개 보류 |
| Stability | DOC-056 | 13 | SUMMARY·partial | 2개 반환, 1개 보류 |
| Stability | DOC-061 | 13 | UNVERIFIED | 4개 문장 모두 보류, 요약·인용 제외 |
| 52주차 | DOC-058 | 13 | UNVERIFIED | 1개 보류, 요약·인용 제외 |
| 52주차 | DOC-062 | 13 | UNVERIFIED | 1개 보류, 요약·인용 제외 |
| 52주차 | DOC-056 | 13 | UNVERIFIED | 2개 보류, 요약·인용 제외 |
| 52주차 | DOC-057 | 13 | NO_RELATED | 요약·인용 제외 |
| 52주차 | DOC-061 | 13 | UNVERIFIED | 1개 보류, 요약·인용 제외 |

문장별 결과를 API claims와 대조하여 **검증 통과 문장만 반환됨**을 확인했다.
NO_RELATED·UNVERIFIED 문서는 Top5 검색 결과에는 남지만 요약/인용에서는 제외됐다.
전체 합계는 SUMMARY 8문서, NO_RELATED 2문서, UNVERIFIED 5문서다.

## 스키마·출처·감사 기록·기존 생성기

- 실제 응답을 기존 `SearchAnswerOut` Pydantic 스키마로 검증하고,
  auto-search의 query_source/request_text/Top5 불변도 별도로 검사했다.
- 인용 **15/15건**이 응답 Top5의 정확한 문서 ID·버전·SHA에 연결됐다.
- 권한 있는 실제 `/documents/{id}/file` API로 PDF를 받아 HTTP 200·PDF Content-Type·SHA-256을 검사했다.
- 인용 **15/15건**이 해당 PDF의 정확한 페이지 원문에 존재했다.
- 인용의 소제목(머리말 null 포함)과 페이지 범위도 해당 문서의 DB 청크와 **15/15건 일치**했다.
- 예: DOC-021, ID `008710f3-1644-5ae1-9c9b-2ff3a9561578`, `v1.0`, 1페이지 머리말의
  `변경 승인일 2025-07-18 적용 가능일 2025-08-04`를 근거로 두 날짜가 요약됐다.
- 실제 DB에 요청별 `ACTION_ITEMS_EXTRACTED` 성공 이력, Action Item ASSIGNED 상태를 확인했다.
  각 Action Item의 검색 이벤트는 2건(`/search` + `/auto-search`), EA 이벤트는 DS 0건·EA 각각 1건이었다.
- EA 감사 기록의 Jev 모델·Qwen 모델·simple 프롬프트 버전·답변 해시가 실제 응답과 일치했다.
- 운영 factory 실체: **SimpleAnswerGenerator → ExperimentOllamaBackend**.
  계측 합계는 Jev 4회, simple_run 3회, document_result 15건, simple_answer 3건이다.
  **기존 LocalAnswerGenerator.generate 호출은 0회**였다.
- 계측 wrapper는 원래 함수를 그대로 호출하고 결과를 기록했다. 응답·라우팅·프롬프트를 대체하지 않았다.

## 지연·타임아웃·오류 응답

- 실제 EA HTTP 응답은 63.260초/54.742초/30.735초, 모두 200으로 완료됐고 타임아웃은 없었다.
  날짜 요청은 60초를 넘어서도 끊기지 않았다.
- Qwen 어댑터 전체 처리 시간: 62.887초/54.344초/30.320초.
- HTTP 검증 클라이언트의 timeout은 900초다. **이번 결과가 브라우저나 프록시 timeout을 검증한 것은 아니다.**
- 직전 실험의 85~129초와 이번 지연은 다른 요청·실행 조건의 측정값이다. 이번에 85~129초 구간의
  실제 HTTP 요청을 재현하지 않았으며, 그 구간의 타임아웃 통과를 주장하지 않는다.
- EA 처리 중 `/health`는 200·62.9ms. 없는 Action Item은 404·38.0ms,
  actor 헤더 누락은 403·7.9ms였다. 이 거부 요청은 추가 Jev/Qwen 호출을 만들지 않았다.
- 동시 EA·대기열·연결 취소·실제 모델 timeout/장애 주입은 미검증이다. 실행 환경은 중단하거나 변경하지 않았다.

## 발견한 품질 문제와 미검증 범위

1. **질문 관련성 일부 실패**: Stability 함량값 요청에 DOC-057의 “시료 인계 60분” 문장이
   검증을 통과해 반환됐다. 원문에 있는 사실이지만 사용자가 묻는 함량값의 답은 아니다.
   날짜 요청의 DOC-029에서도 일반적인 승인/실행 설명이 남았다.
   따라서 “관련 없는 요약은 전부 제외된다”는 조건은 완전 통과로 표시하지 않는다.
2. **완전성 보장 없음**: Stability 요청의 수치 문장 여러 개가 검증에서 보류됐다.
   ANSWERED가 요청한 모든 시점의 값이 제공됐다는 뜻은 아니다. 이번 검증은
   문장 보류가 응답에 반영됨을 확인했으며, 모든 보류의 적정성을 수동 채점하지 않았다.
3. **다중 출처 중복 표시 및 문서별 보류 안내 부족**은 기존 어댑터 제약 그대로다.
   API는 partial·문서별 보류 이유를 별도 노출하지 않는다.
4. **브라우저 표시·로딩·버튼·프록시·프론트 timeout은 미검증**이며 별도 단계다.
5. **복수 Action Item GPT 문장 분리, 대규모 의미 정확도, 실제 모델 장애·장시간 동시 요청**은 미검증이다.

프롬프트·검증기·생성 옵션을 완화하거나 테스트 결과를 위해 API 응답을 바꾸지 않았다.
품질 문제의 해결은 동결 계약 변경 없이 가능한 범위를 먼저 설계·합의해야 하며,
현재 결과만으로 무조건적인 main 병합을 권하지 않는다.

## 증적·재현 도구

Git 제외 디렉터리 `storage/final-integration-20261116/`에 실제 요청·응답과 계측 자료를 보존했다:

- `http-ds.json`, `http-dates.json`, `http-stability.json`, `http-absent.json`
- `verified-all.json`: 저장된 실제 응답을 모델 재호출 없이 독립 검증한 최종 결과
- `db-verification.json`: 읽기 전용 DB 대조·추출/검색/EA 감사 기록
- `section-factory-verification.json`: 소제목/페이지 및 factory 옵션 대조
- `http-error-health.json`, `trace.jsonl`

검증 코드:

- `infra/e2e/simple_final_http_e2e.py`: 실제 감사 요청 생성·확정·검색·Jev/Qwen API 호출
- `infra/e2e/simple_final_verify_saved.py`: 저장된 응답·PDF·문서별 보류를 독립 검증
- `infra/e2e/simple_final_db_checks.py`: 격리 백엔드 내부의 읽기 전용 DB 검증

날짜 케이스의 첫 검증 실행은 PDF 파서가 반환하는 `list[str]`을 페이지 객체로 취급한
**검증 스크립트 오류**로 API 응답 수신 뒤 종료됐다. 이 오류는 제품 API 오류가 아니다.
스크립트의 타입 처리를 수정했고, 같은 저장 응답을 `simple_final_verify_saved.py`로
전부 재검증했다. GPT/Jev/Qwen 재호출이나 원래 응답 변경은 하지 않았다.

직전 통합 준비 단계에서 현재 기능 코드의 기존 회귀 **305개 통과(48.13초)**,
프론트 회귀 **41개 통과**, 타입 검사 성공을 확인했다. 이번 단계의 추가 변경은
검증 도구·보고서이며 운영 생성기·동결 모듈·프론트 코드는 변경하지 않았다.
