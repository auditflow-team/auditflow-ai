# STEP 3 — 2차 운영 입력 실행 기록 인계

SIMULATION / NOT FOR REGULATORY USE

**50문항 추출 완료가 아닙니다. G061 호출에서 APIConnectionError로 응답을 받지 못해 중단했습니다.**
재시도하지 않았으며 G062~G110의 미실행 49건을 실패로 위장하지 않았습니다.

## 전달 파일

`secondary/action-item-inputs.json` — 38,462 bytes

SHA-256: `3c101f27100a4331eb8d868465858e30be9fd0fe2bf94b7e846fff73fd12c819`

이 파일은 **고정된 실행 관측 기록**입니다. 유효한 50건의 추출 입력이 완성됐다는 뜻이 아니며,
2차 검색 후보 실행용 입력으로 사용하면 안 됩니다. 해시 계산 후 수정하지 않았습니다.

| 구분 | 건수 |
|---|---:|
| 원문 문항 보존 | 50 |
| 모델 호출 시도 | 1 |
| 성공 | 0 |
| 실제 시도 후 실패 | 1 |
| 미실행 | 49 |
| 수신 모델 응답 | 0 |
| 생성 Action Item | 0 (모델 응답 없음; 추출이 0개였다고 판정한 것은 아님) |

실패: G061, MODEL_OR_PARSE_FAILURE / APIConnectionError.
미실행: G062~G110, RUN_STOPPED_APIConnectionError, success=null, model_call_count=0.
SDK 예외 원문에는 요청·키가 들어갈 수 있어 저장하지 않고 오류 유형만 보존했습니다.
서버 접수 여부·실제 사용량·과금은 응답이 없어 확인할 수 없습니다.
JSON usage=0과 estimated_cost_usd=0은 수신 응답 합계일 뿐 실제 무과금을 의미하지 않습니다.

## 계약·출처

예림님의 STEP 3 확인을 실행 전 addendum A9에 추가·커밋했습니다.
query 50개를 감사 요청 원문으로 그대로 사용하고, 문항 1개=감사 요청 1건입니다.
성공=정확히 Action Item 1개 + BLOCKING 없음 + request_text 존재.
0개/복수/BLOCKING/NULL/모델·파싱 오류는 실패이며, 미실행은 별도 집계합니다.

- code_commit: `754289434986b7e7dfc4d5a32ee89f139d137f17`
- data_commit: `f7b82267e35c522c9e046f5f5f4ef921f1e438ed`
- runtime_commit: `f9098a6ad3fb69053ecde30b795d365d10162d60`
- 요청 모델: `gpt-5.4-mini`
- 실제 snapshot: **NOT_PROVIDED — 응답 없음.** 공식 문서의 snapshot을 실제 응답값으로 채우지 않음.
- prompt_version: `action-item-extraction/v2.1.1`
- METHOD_VERSION: `request-text/v2.1-original-span-ids`
- auditor_id: `bae88871-8402-5b92-8dcb-2c0a09686555`
- audit_session_id: `01f494c3-a3b7-503f-a8fa-3b22fd410754`

고정 ID는 평가 메타데이터만 사용하고 DB에 생성하지 않았습니다.
원문 파일 `secondary/raw-requests.json` SHA-256:
`8d10f0a9e41fefa2c2718833f920aa535fafe7efaae34ed19408c47668b00926`.
승인 엑셀의 query_id/query 두 열만 읽었으며 원문·순서·ID·해시를 50개 모두 검증했습니다.
Gold Scope·정답·함정·answer·evidence는 추출 경계와 외부 payload에 전달하지 않았습니다.

## 실행 전 확인과 결과 검증

- 키·모델 GET 조회는 PASS였고, 당시 생성 호출은 0회였습니다.
- 실제 POST 추출의 첫 시도에서 연결 오류가 발생했습니다. GET 성공으로 생성 성공을 가정하지 않았습니다.
- 실제 SDK wrapper 생성 및 자동 retry=0 확인. 프롬프트·스키마·temperature 등 운영 요청은 그대로 사용.
- 외부 tracing=false, OTEL disabled. API payload는 운영 system prompt+검증된 원문+구조 출력 스키마뿐.
- 공식 단가 확인 후 입력 크기와 문항당 출력 1,000토큰 가정 비용 약 $0.41로 계획. 실제 비용은 미확인.
- 변경된 집계·실행 구분 개발 Fixture 24개 PASS. 실제 결과 50행의 원문/ID/순서/해시/고정 ID/집계 검증 PASS.
- `action-item-inputs.started.json`과 문항별 `action-item-inputs.events.jsonl` 보존.
- 1차 SHA `05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58` 유지.
- 다른 세션 DB·GPU·Docker를 조회·변경하지 않았고, 2차 B0/B2 후보는 생성하지 않았습니다.

## 예림님께 전달할 메시지

> 확정된 STEP 3 원문·성공 계약을 등록하고 1회 추출 실행을 시작했으나, G061에서 APIConnectionError로
> 모델 응답을 받지 못했습니다. 재시도 없이 성공 0·실패 1·미실행 49로 구분한 50행 기록을 보존했습니다.
> 파일은 secondary/action-item-inputs.json, SHA-256은
> 3c101f27100a4331eb8d868465858e30be9fd0fe2bf94b7e846fff73fd12c819 입니다.
> 아직 완성된 50문항 운영 입력이 아니므로 A7 입력 고정 완료 또는 2차 후보 실행 가능 상태로 처리하지 말아 주세요.
> A7 해시 기록은 예림님 담당으로 남겨 두었습니다. 1차 후보는 변경하지 않았습니다.

남은 작업은 API 연결 문제 확인과 미실행 49문항의 후속 처리 방안 결정입니다.
현재 실행 파일·시작 영수증은 삭제/덮어쓰지 않았고 실패 문항 재호출이나 코드 변경 후 재실행도 하지 않았습니다.
