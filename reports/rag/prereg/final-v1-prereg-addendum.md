# 최종 시험셋(final v1) 사전 등록 추가 기록 (addendum)

> 본 문서: [final-v1-prereg.md](final-v1-prereg.md) (커밋 `69b5c70`). 이 기록은 본 문서의 설정·기준을 바꾸지 않습니다.
> 순서대로 덧붙이기만 하고, 이미 적은 항목은 고치지 않습니다.

## A1. 시험셋 봉인 — 2026-11-13 (후보 생성 전, 결과 확인 전)

| 항목 | 값 |
|---|---|
| 파일 | `AuditFlow_AI_GoldSet_추가 G061_110.xlsx` (작성: 유수환) |
| 위치 | 신예림 Google Drive, 파일 ID `1rOBQaAmhoTkyGXO2f3HKvHvnGcuQ-mby` (Drive 수정 시각 2026-11-13T02:26:34Z) |
| 크기 | 51,322 bytes |
| **SHA-256** | **`be1ed7a699b61345be6d68d0be3a7b6ee2a38b71fdca868f94e5e17a583274c7`** |
| 평가 대상 | `Gold Set` 시트 50행, `query_id` G061–G110, `split = final`, `source_dataset = final_v1` |
| 구성 | 문서 요청형 24 (`route_label = DOCUMENT_SEARCH`) + 본문 사실형 26 (`EVIDENCE_ANSWER`). Scope 필터 있음 41 · 없음 9 |

이 해시와 다른 파일은 최종 비교에 쓰지 않습니다. 이후 라벨 수정이 필요하면 새 파일·새 해시로 다시 봉인하고, 그 사실을 A2 이후에 기록합니다.

### 라벨 검토 기록

| 검토 | 범위 | 방법 | 결과 |
|---|---|---|---|
| 기계 대조 (Claude Code) | 본문 사실형 26문항, 근거 인용 36개 | `pdftotext`로 적힌 쪽에서 인용문 검색(공백·대시 차이 무시) | 36/36 해당 쪽에 그대로 있음 |
| 기계 대조 | 50문항 | 정답·함정 문서 ID 존재, 정답·함정 중복, 정답 문서의 Lot·변경번호·제품이 `metadata_filters`와 일치 | 이상 없음 |
| 기계 대조 | 본문 사실형 정답 문장의 숫자 | 인용문 또는 정답·함정 문서 본문에 있는지 | 모두 근거 있음 (G092 조건은 DOC-062 본문, G098 "46분"은 함정 DOC-091·104 기록값, G086 "0107"은 문서번호) |
| 원문 대조 (신예림) | 문서 요청형 24문항 (G061–G084) | 질문 ↔ 정답·함정 문서 대조 | 확인 완료 (2026-11-13) |
| 추가 확인 | G080 | `문서목록` 효력일: DOC-001 v3.1 2023-04-01 ~ 2025-12-31 → 2024년 유효 정답 맞음. 함정 DOC-002 v4.0은 2026-01-01부터, DOC-019는 2025-01-01부터 | 라벨 맞음 |
| 추가 확인 | G084 | DOC-028 본문 "CHG-2507에 제안된 SUP-02가 … 적격한지 판단하는" 공급업체 평가 기록. SUP-02는 다른 문서 20건에도 나오지만 적격성 평가 기록은 DOC-028뿐 | 라벨 맞음 |

### 같이 기록하는 사실

- 문서목록·메타데이터정의·RAG검증연결 시트는 원본 `backend/dummy_data/AuditFlow_AI_문서더미_109건.xlsx`와 셀 단위로 같습니다(문서 메타데이터 변경 없음).
- `변경이력` 시트 마지막 기록은 "G049–G060(content_v1 이관) + G061–G110"이라고 적혀 있지만, 실제 `Gold Set` 시트에는 G061–G110만 있습니다. 평가 대상은 실제 시트의 50행이며 판정에 영향이 없습니다. 작성자 확인: **확인 필요**.
- 기존 Gold v2·Content v1 질문과 문장 틀이 비슷한 문항(예: G065 ↔ G026, G064 ↔ G017)이 있으나 Lot·변경번호·정답 문서가 모두 다릅니다. 문항을 빼지 않습니다.
- "일부러 구판·미승인·다른 범위 문서를 요청"하는 문항(G061–G066 등)은 S7·L2 설계상 불리할 수 있습니다. 본 문서 §7에 따라 그대로 평가하고, 결과 보고 때 이 유형을 따로 나눠 보여 줍니다(판정 기준은 그대로).
- 후보 생성(본 문서 §5-③) 실행기는 `Gold Set` 시트에서 `split = final`인 행만 읽어야 합니다.

## A2. 코드 변경과 회귀 확인 — 2026-11-13 (후보 파일 수령 전, 결과 확인 전)

본 문서 §6에서 허용한 **입력·출력 경로 옵션만** 추가했습니다. 규칙·프롬프트·모델 설정·지표 계산은 바꾸지 않았습니다.

| 파일 | 변경 | 새 SHA-256 |
|---|---|---|
| `selfquery.py` | `--input <후보 파일>`, `--set <셀>=<키>`, `--out <경로>` 추가. 없으면 기존과 같음 | `1bc126f04c998f2d1be67521c514739f46b3862579887cb1fa6261faf1dec4a7` |
| `hn_llm_rerank.py` | `--input`, `--set`, `--out` 추가, `--only`를 `--local`에도 적용(최종 실행은 L2만) | `15773d2510c5ec8a2dc3f78ee79ebb8421e3111e029b46781f0d682f8e348c50` |
| `final_judge.py` (새 파일) | 사전 등록 §4 판정 계산. 봉인 해시·문항 50개·질문·라벨·B2 재계산 대조 후 실행 | `e8c23fb866f8152e27ec8c175a06b5b14b2dd086162328c8fb532c14affe3423` |
| `final_regress_check.py` (새 파일) | L2 회귀 비교용 | `4305d8e11f9d21cb8ee51f6a2d68ff2e6b9350aecf07545b66b893687a0736c4` |

회귀 확인

| 대상 | 방법 | 결과 |
|---|---|---|
| S7 | 기존 E16 입력으로 `selfquery.py --v2` 3가지(옵션 없음 / `--input` / `--input --set`) 실행 → 커밋된 `selfquery-v2.json`과 비교 | **PASS** — prereg·conditions·summary·per_query 모두 같음, 입력 해시 같음 |
| LLM 스크립트 흐름 | `--dry-run` 기본·`--s7`·`--local`, 그리고 `--local --only L2-LIST-PLAIN --input --set` | **PASS** (모든 변형 == 기준 순위) |
| L2 실제 회귀 | PC에서 `--local --local-model qwen3.5:9b --repeat-index 1 --only L2-LIST-PLAIN --out regress-l2-rep1.json` → `final_regress_check.py`로 커밋된 rep1과 비교 | **대기 (PC 실행 필요)** — PASS 전에는 최종 실행하지 않음 |
| 전체 흐름 시험 | 가짜 후보 파일(E16 개발용 문항을 G061–G110 번호로 담은 것, **실제 최종 결과 아님**) → S7 → L2(가짜 로컬 서버: 항상 원래 순서 반환) → `final_judge.judge()` | **PASS** — 가짜 서버 L2 지표 == B2 지표, 입력 해시·B2 대조 문제 없음. `final_judge.py --selftest`도 PASS |

최종 시험셋 문항 자체는 이 시험들에 쓰지 않았습니다.

## A3. L2 실제 회귀 확인 — 2026-11-13 12:09 (사용자 PC, 후보 파일 수령 전)

| 항목 | 값 |
|---|---|
| 명령 | `hn_llm_rerank.py --local --local-model qwen3.5:9b --repeat-index 1 --only L2-LIST-PLAIN --out reports/rag/results/regress-l2-rep1.json` |
| 실행 | 호출 0 · 캐시 86 · 형식 오류 0 (기존 rep1과 같은 프롬프트라 저장 응답을 그대로 씀) |
| 비교 | `final_regress_check.py regress-l2-rep1.json hn-llm-local-qwen3.5-9b-rep1.json B2 L2-LIST-PLAIN` |
| 결과 | **REGRESSION PASS** — B2·L2 요약·문항별 결과 모두 같음 |

→ §6 회귀 조건 충족. 최종 시험셋 후보 파일을 받으면 S7 1회, L2 3회 실행 후 `final_judge.py`로 판정합니다.

## A4. 2차(보조) 트랙 등록 — 운영 입력 기준 — 2026-11-13 (최종 시험셋 결과 확인 전, 최윤지 합의)

본 문서의 1차 트랙(Gold 질문 + Gold Scope OFF/ON, §3~§7)은 **그대로** 두고, 채택 판정도 1차 결과로만 합니다.
2차 트랙은 "운영 흐름이 만든 입력에서도 결과가 유지되는가"를 **보고**하는 보조 트랙입니다. 채택 판정을 바꾸지 않습니다.

| 항목 | 내용 |
|---|---|
| 목적 | 실제 운영 경로(Action Item 추출 → Scope 보정 → request_text 생성 → 확정 전 검증 게이트 → B0)에서 들어가는 검색 질문·범위로 같은 후보를 비교 |
| 시험셋 | 1차와 같은 봉인 파일 (A1, G061–G110 50문항) |
| 입력 | 질문 = 각 문항의 `request_text`, 범위 = 추출·보정된 Scope (Scope OFF 칸 없음 — 추출 Scope 1칸) |
| 입력 생성 | PR #161·#162 로직이 main에 확정된 뒤, 최윤지가 50문항 입력을 **한 번만** 생성해 파일로 고정. 모델 스냅샷·프롬프트 버전·request_text 규칙 버전(`METHOD_VERSION`)을 파일에 기록. 신예림이 파일 SHA-256을 이 addendum(A5)에 기록한 뒤 후보 생성 |
| 실패 처리 | 추출 누락·과분할·게이트 차단·request_text 없음은 그 문항을 **실패로 셈**(빼지 않음). 문항별 사유를 함께 기록 |
| 후보 | 1차와 같은 B0 · B2 · S7 · L2 (설정 동일, L2 3회) |
| 후보 파일 | E16 `ce5-report.json` 형식, `per_query[<키>][qid].query` = request_text, 같은 행에 `gold_query`·`scope`도 기록 |
| 판정 | 1차와 같은 C1~C4 숫자로 계산해 **보고만** 함. B0 비교 대상은 같은 2차 입력의 B0 |
| 함께 보고 | 문항별 Gold 질문 ↔ request_text, 1차 대비 차이(질문이 바뀐 영향 vs 검색 단계 실패 구분). G050은 Gold 원문으로도 26위인 검색 단계 실패로 따로 표시(1차·2차 공통 메모, 최윤지 보고) |
| 코드 변경 | `final_judge.py`에 2차 모드 추가: 질문 대조 기준을 봉인 Gold 질문 대신 **고정된 2차 입력 파일의 request_text**로 바꾸는 옵션만. 판정 계산은 그대로. 추가 후 1차 모드 회귀(자체 시험·흐름 시험) 결과를 A5에 기록 |
| 쓰지 않는 것 | Dev38 `e2e_input.json`(E2E strict 111/114, 반복 튜닝에 쓴 개발 데이터) — 스크립트 동작 확인용으로만 사용, 판정·보고 수치에 넣지 않음 |

## A6. 실행 전 데이터 출처 변경 및 최종 어댑터 준비 — 2026-11-13 (최종 후보 생성 전)

사용자의 STEP 1 명시적 결정으로 PR #163의 파일을 최종 평가 입력으로 사용합니다.
이 기록은 A1의 봉인 해시를 수정하거나 원본과 동일하다고 간주하지 않습니다.

| 항목 | 고정값 |
|---|---|
| 운영 Action Item 기준 `code_commit` | `754289434986b7e7dfc4d5a32ee89f139d137f17` |
| 데이터 `data_commit` | `f7b82267e35c522c9e046f5f5f4ef921f1e438ed` |
| 데이터 경로 | `backend/dummy_data/gold_final_v1/AuditFlow_AI_GoldSet_final_G061_G110.xlsx` |
| 파일 크기 | 19,814 bytes |
| 사용 승인된 SHA-256 | `c9328cf3ab1c0cbc3681dee0bd9c715c7f766fffb3765a9692afab1bc92d85d2` |
| 기존 A1 SHA-256 | `be1ed7a699b61345be6d68d0be3a7b6ee2a38b71fdca868f94e5e17a583274c7` — 그대로 보존 |
| 차이 | 파일명·크기·바이트 해시가 다름. 원본 변환의 셀 단위 동등성을 주장하지 않음 |
| 최종 평가 범위 | Gold Set 시트의 `split=final`, `source_dataset=final_v1`, G061~G110 정확히 50개 |
| 라우팅 필드 | route_label 빈 값 24행·EVIDENCE_ANSWER 26행. 임의 보정하지 않고 B0/B2 검색에 라우팅 라벨을 쓰지 않음 |

1차는 §3~§5의 B0=E16 A.base, B2=E16 B.cerrf, Gold query와 Scope OFF/ON, Top10을 유지합니다.
채택 기준·BM25·Dense revision·RRF·CE revision·길이·배치·tie rule은 변경하지 않습니다.
개발용 E16 실행기를 최종 질문에 직접 실행하지 않고 `rag_gold_v2.final_candidates` 입력 어댑터를 사용합니다.
E16 재사용 소스는 `5938dc34bbae877abd068296a6ae76908d82d100`의 ce5/cerrf/fusion/exp_c/challenge_eval이며,
기존 운영 Action Item 파일과 검색 알고리즘은 code_commit의 내용 그대로 검증합니다.

2차는 A4에 따라 원문과 question_id만 추출 경계에 전달합니다. 사용자는 이번 엑셀의 같은 50문항을
2차 대상으로 지정했으나, `query`가 사전 등록된 감사 요청 원문이라는 명시적 근거는 아직 없습니다.
따라서 query를 자동으로 raw_text로 복제하지 않습니다. 근거와 원문 파일 해시를 기록하기 전 외부 추출은 보류합니다.

Action Item별 안정 ID(UUIDv5: dataset/question_id/raw SHA/순서), 질문 매핑, 개별 추출 Scope와 request_text,
실패·NULL·게이트 차단을 기록할 수 있도록 어댑터를 구현합니다. 이는 **준비된 제안 형식**이며
문항별 복수 Action Item 결합 순위·실패 지표는 확정하지 않습니다. 해당 계약 전에는 문항 점수를 계산하지 않습니다.
2차는 추출 Scope 한 칸만 사용하고 1차 채택 판정에 합치지 않습니다.

A5는 아직 완료되지 않았습니다. 실제 입력 고정 후 SHA-256·모델 응답 스냅샷·버전·실행 커밋과
필요한 2차 판정기/1차 회귀 기록을 A5에 추가해야 합니다. 현재 문서는 A5 완료를 대체하지 않습니다.

실행 전 조건: 이 기록과 코드 커밋, 개발 검증 PASS, 읽기 전용 코퍼스의 E16 지문 일치,
병렬 GPU 작업 격리, 외부 추적 비활성화를 모두 확인합니다. 모델 파일은 로컬 고정 revision만 사용합니다.
허용된 원문 외 GMP 문서 제목·본문·청크·검색 결과·Gold 정답을 외부로 전송하지 않습니다.
실행 시작 영수증과 출력은 배타적 생성으로 보존하며, 실패 후 자동 재시도·결과 덮어쓰기는 금지합니다.
최종 결과를 본 뒤 설정을 변경하거나 재실행하지 않습니다.

## A7. STEP 2 실행 전 Scope 입력 경계 수정 — 2026-11-13

기존 평가 컨테이너 `auditflow-rag-step1`이 정상 종료돼 있어 55434 접속이 실패했습니다.
컨테이너를 재생성/재적재하지 않고 기동한 뒤 읽기 전용으로 기존 DB를 검증했습니다.
109문서·1393청크, input fingerprint `b45693100469da8eb3c92b3ebb4d04d20ec01a7ed0b919cbf5fc43a1acad5e8e`,
문서 버전 SHA `84a7c57ce3869a1d47f15892c3cf36e0f1df80d3dd1596f38df39c45736441f2`,
모델 태그 `a294c9f1611c0820`이 기존 E16과 일치했습니다. PostgreSQL 16.15, pgvector 0.8.7.

1차의 최초 CLI 진입은 모델 로드·검색·실행 시작 영수증 생성 전에 ValueError로 중단됐습니다.
최종 로더의 dict형 Gold Scope를 기존 `scope_from_gold`의 `(key, value)` 쌍 목록 계약으로
변환하지 않은 입력 어댑터 오류입니다. 호출 경계에서 `tuple(filters.items())`로 변환합니다.
기존 scope_from_gold, Scope mask, 검색·CE·지표 알고리즘과 설정은 변경하지 않습니다.
비어 있지 않은 Scope 개발 Fixture로 이 경계만 검증한 뒤 새 고정 config를 생성합니다.
기존 config·manifest·해시·검증 기록을 덮어쓰지 않고 STEP 2 기록을 별도로 추가합니다.

이번 중단에서 최종 순위·지표를 보거나 생성하지 않았습니다. 첫 실제 최종 추론은 이 변경을
커밋한 뒤 1회 실행하며, 결과 확인 후 설정 변경·선택적 재실행을 하지 않습니다.
A5는 2차 고정 입력 해시 인계 조건이고 1차 생성의 선행 조건이 아닙니다.

## A8. 1차 최종 후보 인계 — 2026-11-13 (실행 후 기록, 설정 변경 없음)

- 실행 커밋: `d3b0bac05d5f4cebec0cf4d59dc2ce79423b0baf` (A7과 입력 경계 수정 등록 후).
- 파일: `reports/rag/final-candidates/primary/primary-candidates.json`.
- 크기: 395,432 bytes.
- SHA-256: `05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58`.
- G061~G110 50문항, split=final, Gold query, Scope OFF/ON, E16 A.base/B.cerrf.
- 첫 실제 최종 추론 1회 완료. A7의 CLI 중단은 모델·검색·실행 영수증 생성 전이었음.
- 100 Scope 셀·200 B0/B2 셀의 ID/질문/Scope·Top10·CE-RRF 순위 규칙과 지표 재계산 PASS.
- 임베딩 호환성 probe 최소 cosine: 0.9999997615814209 (기준 0.9999).
- 결과 확인 후 알고리즘·설정 변경이나 재생성 없음. 출력 파일 해시 계산 후 수정 없음.
- 2차 원문 계약은 아직 확인되지 않았으며, 2차 입력·후보와 A5는 미완료. A5를 1차 실행 조건으로 쓰지 않았음.

## A9. STEP 3 확정 2차 원문·문항 성공 계약 — 2026-11-13 (최종 추출 전)

사용자 STEP 3에서 전달한 신예림 확인에 따라 다음 계약을 확정합니다. A4/A6/A8의 과거 상태 기록은 고치지 않습니다.

- PR #163 데이터 커밋 `f7b82267e35c522c9e046f5f5f4ef921f1e438ed`의
  `backend/dummy_data/gold_final_v1/AuditFlow_AI_GoldSet_final_G061_G110.xlsx`,
  SHA-256 `c9328cf3ab1c0cbc3681dee0bd9c715c7f766fffb3765a9692afab1bc92d85d2` 사용.
- query_id와 query 두 열만 읽어 G061~G110 순서대로 분리. query 50개를 감사 요청 원문으로 그대로 사용.
  문항 1개=요청 1건. 문장 수정/재작성/정답 기반 보정 없음.
- Gold Scope·정답·함정·answer·evidence는 외부 payload와 추출/Scope 보정 입력에서 제외.
- 순수 운영 함수는 `754289434986b7e7dfc4d5a32ee89f139d137f17` 내용 그대로 사용.
  GPT-5.4-mini → Python Scope 보정 → 중복/부서 처리 → request_text → 기존 두 게이트.
- 전체 공통 auditor_id: `bae88871-8402-5b92-8dcb-2c0a09686555`.
- 전체 공통 audit_session_id: `01f494c3-a3b7-503f-a8fa-3b22fd410754`.
  고정 UUIDv5 평가 메타데이터이며 공유 DB에 요청·세션·감사관 레코드를 만들지 않음.
- 성공=Action Item 정확히 1개 AND 두 게이트 BLOCKING 없음 AND request_text 존재.
- 0개/2개 이상/BLOCKING/NULL request_text/모델·파싱 오류는 모두 실패.
  한 문항에 실패 사유가 여럿이면 모두 보존하며 유형별 합계는 실패 문항 수보다 클 수 있음.
- 실패·미실행 포함 50행 보존. SDK 자동 retry=0, 문항별 최대 1회, 실패 수동 수정·재호출 없음.
  인증/권한/모델/쿼터/연결 등 전체 API 장애로 중단되면 뒤 문항은 NOT_EXECUTED로 구분.
- 프롬프트 `action-item-extraction/v2.1.1`, METHOD_VERSION `request-text/v2.1-original-span-ids` 고정.
  요청 모델은 gpt-5.4-mini. snapshot은 실제 응답 model만 기록하고 미제공 시 만들지 않음.
- 실제 추출 전 키·모델은 GET 모델 조회로 확인. tracing=false, OTEL disabled.
  공식 입력/캐시입력/출력 단가 $0.75/$0.075/$4.50 per 1M tokens (2026-11-13 확인).
  실제 usage와 비용 추정치를 기록. 운영 요청에 새 출력 한도·프롬프트·모델 옵션을 추가하지 않음.
- 최종 raw source: `reports/rag/final-candidates/secondary/raw-requests.json`,
  SHA-256 `8d10f0a9e41fefa2c2718833f920aa535fafe7efaae34ed19408c47668b00926`.
- 실행 시작 영수증·문항별 저널·최종 출력은 배타적 생성하고, 해시 계산 후 파일을 수정하지 않음.
- 이번 STEP 3는 운영 입력 고정만 수행. 2차 B0/B2 후보는 생성하지 않음.
- 입력 해시 등록은 사용자가 지정한 **예림님의 A7 기록 담당**으로 인계. 이 문서는 그 완료를 뜻하지 않음.
  로컬의 기존 A7(과거 Scope 입력 경계 수정 기록)을 덮어쓰거나 번호를 재사용하지 않음.
