# STEP 4 — 2차 B0/B2 최종 후보 인계

SIMULATION / NOT FOR REGULATORY USE

근거: prereg A4(2차 트랙)·A6(실패 처리), 예림님 addendum A10(`origin/experiment/rag-report-yerim` 커밋 `7c51763`, 입력 SHA 기록 확인).
이번 단계는 후보 생성까지입니다. **S7/L2 실행과 판정은 하지 않았습니다(예림님 담당).**

## 결과

| 구분 | 문항 | 검색 셀 (B0/B2) |
|---|---:|---:|
| 전체 | 50 | 100 |
| 추출 성공 → 검색 실행 | 46 | 92 |
| 추출 실패 → 검색 미실행 | 4 | 8 |
| 입력 계약 실패(Scope 1칸 미확정 등) | 0 | — |

미실행 4문항(후보 문서 없음, 삭제하지 않음):

| 문항 | 추출 실패 사유 |
|---|---|
| G078 | MULTIPLE_ACTION_ITEMS |
| G083 | MULTIPLE_ACTION_ITEMS, GATE_BLOCKING, REQUEST_TEXT_MISSING |
| G100 | MULTIPLE_ACTION_ITEMS |
| G109 | ZERO_ACTION_ITEMS |

G078·G100은 분리된 Action Item 2건이 각각 READY였지만, 문항 단위 성공 계약(정확히 1개)에 따라 검색하지 않았습니다.

## 전달 파일

`secondary/secondary-candidates.json` — 217,162 bytes

SHA-256: `4d1f9242bfdb698f2c78c7af9e6f3e339776299bda3d4b74833daa2f49193559`

함께 보존: `secondary-candidates.started.json`, `validation/step4-readiness.json`,
`validation/step4-output-validation.json`, `validation/yerim-addendum-a10-7c51763.md`(A10 확인에 쓴 파일 사본),
`manifest-step4.json`, `sha256-step4.txt`. 해시 계산 후 출력 파일은 수정하지 않았습니다.

## 파일 형식 (평가기 연결용)

- `per_query["secondary"][qid]` — 50행, G061..G110 순서.
- 성공 행: `query` = `request_text`, `scope` = 추출 Scope 1칸, `gold_query`(원문 보존), `relevant`/`hard_negatives`(평가용),
  `extraction_status=SUCCESS`, `search_status=EXECUTED`, `extracted` 셀 = E16 `finish_cell` 출력.
  - **B0** = `extracted.B.base` (= `extracted.A.base`, E16 A.base)
  - **B2** = `extracted.B.cerrf` (E16 B.cerrf), CE 행은 `extracted.B.ce`
- 실패 행: `query=null`, `request_text=null`, `scope=null`, `extracted=null`, `extraction_status=FAILED`,
  `extraction_failure_reasons`, `search_status=NOT_EXECUTED`, `candidate_status=NO_CANDIDATES`, 분리된 Action Item 기록(`extraction_action_items`).
- 1차와의 차이: 1차 행에는 `off`/`on` 셀이 있고, 2차 행에는 `extracted` 셀 1개뿐입니다(A4: Scope OFF 칸 없음).
  `final_judge.py` 2차 모드에서는 셀 키 `extracted`, 실패 행(`extracted=null`)을 A6 규칙대로 0으로 셈하도록 연결이 필요합니다.
- `gold_scope_metric_only`: Gold Scope는 검색이 끝난 뒤, 수정하지 않은 `finish_cell` 안에서 `hn_scope` 지표 계산에만 씁니다(1차와 같은 방식). 검색 입력에는 들어가지 않습니다.
- `summary.secondary`: A6/A10 기준(분모 50, 실패 0점) 값과, 검색을 실행한 46문항만의 **참고** 값을 함께 기록했습니다. 판정은 하지 않았습니다.

## 검색 설정·코퍼스

- B0 = E16 A.base, B2 = E16 B.cerrf, top_n 10, depth 50, RRF k 60, BM25 k1 1.2 / b 0.75.
- 임베딩 `BAAI/bge-m3@5617a9f6…:a294c9f1611c0820`, 재정렬 `BAAI/bge-reranker-v2-m3@953dc6f6…` float32 CUDA, HF 오프라인.
- 코퍼스: 문서 109 · 청크 1393, input/document-version/vector/scope 지문이 **1차 후보 파일과 동일**. 임베딩 호환성 최소 cosine 0.9999997615814209(기준 0.9999).
- DB: 이미 실행 중이던 전용 `auditflow-rag-step1`(127.0.0.1:55434)에 읽기 전용(`transaction_read_only=on`)으로 연결. 재기동·재적재·쓰기 없음.
- 검색 함수(`rank_inputs`, `finish_cell`, `local_search_batch`, `load_readonly_database`, `corpus_fingerprint`)는 1차 실행 커밋 `d3b0bac`와 AST 단위로 동일.
- 외부 API 호출 0. 다른 Compose 프로젝트(`auditflow-aiv`)·컨테이너·GPU 작업은 건드리지 않음. Holdout22 미접근.

## 실행 출처

- run_id `9bc8a2c7-8a51-4326-8fc5-bee6d0de50e0`, runtime_commit `a284eda2de8cf27e63d62634a505d11d9c05ab61`
- 실행기 `scripts/rag_final_step4_secondary.py`(실행 전 커밋). frozen config `step3-frozen-config.json` (`12340d90…`).
- 기존 `final_candidates secondary` 명령을 쓰지 않은 이유: 이 명령은 READY Action Item을 모두 검색하므로(G078·G100의 분리 항목 4건까지 검색) A10의 문항 단위 계약과 맞지 않습니다. 검색·지표 함수는 그대로 재사용했습니다.

## 검증 (`validation/step4-output-validation.json`, 모두 PASS)

1. G061~G110 정확히 50문항 · 2. 성공 46 / 추출 실패 4 · 3. 성공 문항 query = request_text(입력 파일 값과 동일) ·
4. Scope = 추출 Scope 1칸 · 5. Gold query/Scope/라벨의 검색 입력 유입 0(추출 Scope가 Gold Scope와 다른 문항 27/46) ·
6. 성공 46문항 B0/B2 순위·CE 행 존재 · 7. 실패 4문항 미실행·사유 보존 · 8. E16 설정·코퍼스 지문 일치(1차와 동일) ·
9. 1차 후보 SHA `05d50c88…7f58` 불변 · 10. 2차 입력 SHA `314cdb9c…7f3a` 및 STEP 3 기록 `3c101f27…c819` 불변 ·
추가: 저장된 CE 행으로 B2 top-10 재계산 일치, 집계 수 일치, DB URL·키 문자열 없음.

실행 전 테스트: `pytest ai/tests/test_final_candidates.py ai/tests/test_rag_gold_v2_ce5.py tests/backend/action_items/{test_extraction,test_request_text,test_gate}.py` → `100 passed in 1.95s`.
실행기는 가짜 DB·검색으로 scratch 경로에서 dry run(46 검색/4 미실행, query=request_text 확인)만 했고 전용 단위 테스트는 없습니다.

## 병합 시 해결할 충돌 (수정하지 않음)

addendum 번호: 이 브랜치의 A6~A9(최윤지 기록)와 `experiment/rag-report-yerim`의 A5~A7(신예림 기록)은 번호가 겹치지만 내용이 다릅니다. A10은 예림님 기록입니다.
두 브랜치를 합칠 때 번호를 정리해야 하며, 이번 단계에서는 어느 addendum도 수정하지 않았습니다.

## 예림님께 전달할 메시지

> STEP 4 2차 B0/B2 후보를 1회 생성했습니다. A10(`7c51763`)의 입력 SHA `314cdb9c…7f3a`를 실행 전에 다시 계산해 일치를 확인했습니다.
> 파일: `reports/rag/final-candidates/secondary/secondary-candidates.json`
> SHA-256: `4d1f9242bfdb698f2c78c7af9e6f3e339776299bda3d4b74833daa2f49193559` (217,162 bytes, 실행 커밋 `a284eda`)
> 50문항 중 추출 성공 46문항만 query=request_text, 추출 Scope 1칸으로 검색했습니다(92셀). G078·G083·G100·G109는 검색 미실행(`extracted=null`, 사유 보존) 상태로 포함했습니다(8셀).
> 형식은 `per_query["secondary"][qid]`이고 셀 키는 `extracted`입니다. B0 = `extracted.B.base`, B2 = `extracted.B.cerrf`이며, 1차의 `off`/`on` 대신 셀이 1개입니다. `final_judge.py` 2차 모드에서 이 키와 실패 행 0점 처리를 연결해 주세요.
> 코퍼스 지문과 E16 설정은 1차와 같고, 1차 후보·2차 입력 SHA는 바뀌지 않았습니다. S7/L2와 판정은 실행하지 않았습니다.
> addendum A5~A7 / A6~A9 번호 중복은 병합 때 정리할 항목으로 기록해 두었습니다.
