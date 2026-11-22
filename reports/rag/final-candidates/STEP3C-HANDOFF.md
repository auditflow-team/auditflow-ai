# STEP 3-C — 2차 운영 입력 50문항 재개 실행 인계

SIMULATION / NOT FOR REGULATORY USE

근거: 사전 등록 §7(오류로 끝나지 않은 실행은 같은 설정으로 다시 실행 가능, 사실 기록), 예림님 재개 승인.
범위: G061 재시도 1건 + G062~G110 최초 실행 49건 = 50문항. 문항당 호출 1회, SDK 자동 재시도 0.

## 결과

| 구분 | 건수 |
|---|---:|
| 평가 대상 | 50 |
| 모델 호출(생성) | 50 |
| 수신 응답 | 50 |
| 성공 | 46 |
| 실패 | 4 |
| 미실행 | 0 |

실패 유형(한 문항에 사유가 여럿일 수 있어 합계 > 실패 문항 수):

| 사유 | 건수 | 문항 |
|---|---:|---|
| MULTIPLE_ACTION_ITEMS | 3 | G078, G083, G100 |
| GATE_BLOCKING | 1 | G083 |
| REQUEST_TEXT_MISSING | 1 | G083 |
| ZERO_ACTION_ITEMS | 1 | G109 |
| MODEL_OR_PARSE_FAILURE / 연결 오류 | 0 | — |

- G078, G100: 부서가 달라 운영 병합 규칙이 2건으로 분리(TRAINING/DEVIATION, STABILITY/CAPA).
- G083: Action Item 2건, 두 건 모두 request_text 없음 → 게이트 BLOCKING.
- G109: Action Item 0건.
- 실패 문항은 결과에서 제거하지 않았고, 응답 확인 후 재실행·선별·수정하지 않았습니다.

**G061 재시도:** 응답 수신, SUCCESS. 이전 첫 호출(APIConnectionError, 응답 없음)은
`previous_run` 참조로 연결했으며, 이전 호출의 snapshot은 추정하지 않았습니다(`previous_g061_snapshot_inferred: false`).

## 전달 파일

`secondary/action-item-inputs-recovery.json` — 132,866 bytes

SHA-256: `314cdb9cb3436d6b2547036d19067a4ae5dc038b164046a042d85bd6eb177f3a`

함께 보존: `.started.json`(시작 영수증), `.events.jsonl`(문항별 append journal),
`validation/step3c-readiness.json`, `validation/step3c-output-validation.json`,
`manifest-step3c.json`, `sha256-step3c.txt`. 해시 계산 후 출력 파일 수정 없음.

## 고정 설정

- run_id: `37df1981-4f70-4484-a2a1-f9105ee66aae` (문항별 execution_id = UUIDv5(run_id, question_id))
- runtime_commit: `951d73037ea855ecfbf16be044ac9b87365769b1` (재개 래퍼 등록 커밋)
- code_commit: `754289434986b7e7dfc4d5a32ee89f139d137f17` (BASE_FILES 내용 일치 확인)
- data_commit: `f7b82267e35c522c9e046f5f5f4ef921f1e438ed`, Gold xlsx SHA-256 `c9328cf3…5d2` 불변
- frozen config SHA-256: `12340d904f55cebee09f4d889e4d9fd274b63fbc169bd5a728e284e4e080fd97` (STEP 3와 동일)
- raw-requests.json SHA-256: `8d10f0a9e41fefa2c2718833f920aa535fafe7efaae34ed19408c47668b00926` (STEP 3와 동일)
- 요청 모델: `gpt-5.4-mini` / 실제 응답 snapshot: `gpt-5.4-mini-2026-03-17` (50건 모두 동일, system_fingerprint 미제공)
- prompt_version: `action-item-extraction/v2.1.1`
- METHOD_VERSION: `request-text/v2.1-original-span-ids`
- auditor_id: `bae88871-8402-5b92-8dcb-2c0a09686555`, audit_session_id: `01f494c3-a3b7-503f-a8fa-3b22fd410754` (평가 메타데이터, DB 미기록)

재개 래퍼 `scripts/rag_final_step3c_recovery.py`는 `final_candidates`의 `validate_execution`·`SnapshotLLM`·
`freeze_inputs`·`write_once`를 변경 없이 호출하고 실행 ID·재시도 출처만 덧붙입니다.
추출·Scope 보정·병합·request_text·게이트 로직은 변경하지 않았습니다. 래퍼는 `ai/rag_gold_v2/` 밖에 있어 frozen config의 코드 해시도 그대로입니다.

## 사용량·비용 (API 응답 usage 합계)

- prompt_tokens 73,337 (cached 60,160), completion_tokens 4,371
- 추정 비용 $0.03406425 (단가 $0.75 / $0.075 / $4.50 per 1M, 2026-11-13 확인). 청구서 기준 실제 과금은 미확인.
- 이전 G061 첫 호출의 서버 접수·과금 여부는 여전히 미확인.

## 실행 환경 차이

| 항목 | 이전(STEP 3) | 이번(STEP 3-C) |
|---|---|---|
| 실행 주체 | Codex 샌드박스 | Claude Code, 같은 Windows 호스트 |
| 네트워크 | Codex 세션에서 `127.0.0.1:9` 프록시 보고, 첫 POST APIConnectionError | 프록시 환경변수·WinINet·WinHTTP 모두 없음(직접 연결) |
| 인터프리터 | `.worktrees/rag-work/.venv` (Python 3.12) | 동일 (openai 1.109.1, httpx 0.28.1) |
| 키 출처 | `rag-work/.env`의 OPENAI_API_KEY만 | 동일 |
| 모델·프롬프트·코드·입력·고정 ID | — | 동일 |

실행 전 진단(Gold 문항 미사용, 생성 호출 없음): DNS OK, TCP 443 OK, TLS 1.3 OK,
`GET /v1/models/gpt-5.4-mini` PASS. 실행 프로세스 안에서 생성과 **같은 SDK 클라이언트**로 GET을 다시 확인한 뒤 생성했습니다.
`max_retries=0`, LangChain/LangSmith tracing false, `OTEL_SDK_DISABLED=true`, 사용자 지정 base URL 없음.

## 검증

- 실행 전: `pytest ai/tests/test_final_candidates.py tests/backend/action_items/{test_extraction,test_request_text,test_gate}.py` → `95 passed in 1.54s`.
  래퍼는 가짜 LLM으로 scratch 경로에 dry run(연결 오류 시 중단·NOT_EXECUTED 구분, 재시도 표시, 키 미기록 확인). 래퍼 전용 단위 테스트는 없음.
- 실행 후(`validation/step3c-output-validation.json`): 50문항·순서, Gold xlsx query 열과 원문 동일, 원문 해시,
  문항당 호출 1회·응답 50, 집계 재계산 일치, 성공 계약 재계산 일치, 고정 ID, Gold 라벨 필드 부재,
  기존 STEP 3 출력 SHA `3c101f27…c819` 불변, 1차 후보 SHA `05d50c88…7f58` 불변.
- 키 검사: 처음의 넓은 문자열 검사가 `environment_changes.key_source`의 변수 **이름** `OPENAI_API_KEY`를 잡았음(오탐). 키 값 자체는 새 파일 어디에도 없음을 확인.

## 하지 않은 것

- 기존 `action-item-inputs.json`·journal·started 수정/삭제 없음.
- 2차 B0/B2 후보 생성 없음. DB·GPU·Docker 조회/변경 없음. Holdout22 미접근.
- addendum 기록은 예림님 담당으로 남김(아래 번호 주의).

## 예림님께 전달할 메시지

> STEP 3-C 재개 실행을 완료했습니다. G061 재시도 + G062~G110 최초 실행, 50문항 모두 문항당 1회 호출·자동 재시도 0으로 응답을 받았습니다.
> 결과: 성공 46 / 실패 4 / 미실행 0. 실패는 G078·G100(MULTIPLE_ACTION_ITEMS), G083(MULTIPLE + GATE_BLOCKING + REQUEST_TEXT_MISSING), G109(ZERO_ACTION_ITEMS)이며 연결·파싱 오류는 0건입니다. G061 재시도는 SUCCESS입니다.
> 새 입력 파일: `reports/rag/final-candidates/secondary/action-item-inputs-recovery.json`
> SHA-256: `314cdb9cb3436d6b2547036d19067a4ae5dc038b164046a042d85bd6eb177f3a`
> run_id `37df1981-4f70-4484-a2a1-f9105ee66aae`, runtime_commit `951d73037ea855ecfbf16be044ac9b87365769b1`, 실제 snapshot `gpt-5.4-mini-2026-03-17`.
> 기존 실패 기록 `action-item-inputs.json`(SHA `3c101f27…c819`)은 그대로 보존했습니다.
> 재개 사유·범위·실행 ID의 addendum 기록 부탁드립니다. 다만 로컬 addendum에는 이미 A8(1차 후보 인계)·A9(STEP 3 계약)가 있어 "A8"로 쓰면 번호가 겹칩니다. A10 등 새 번호를 쓰실지 확인 부탁드립니다.
> 2차 B0/B2 후보는 생성하지 않았고, 기록 완료 후 진행하겠습니다.
