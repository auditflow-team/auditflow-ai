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

## A5. 1차 후보 파일 수령·확인 — 2026-11-13 (S7·L2 실행 전, 판정 전)

| 항목 | 값 |
|---|---|
| 생성 | 최윤지 (본 문서 §5-③ 그대로 — 실행 담당 변경 없음) |
| 위치 | `experiment/rag-final-candidates` 커밋 `256be9c`, `reports/rag/final-candidates/primary/primary-candidates.json` (Draft PR #164) |
| **SHA-256** | **`05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58`** (받은 파일로 다시 계산해 일치) |
| 생성 코드·데이터 | `code_commit 7542894`, `data_commit f7b8226` |
| 코퍼스 | `auditflow_rag_structure`, `structure-v1-800`, 109문서 · 1,393청크 (input_fingerprint `b4569310…`) |
| 사용 안 함 | `holdout_used=false`, `holdout22_used=false`, DB 쓰기·재색인 없음 |

판정 전 확인 (`final_judge.check_candidates` — 지표는 계산하지 않음)

| 확인 | 결과 |
|---|---|
| 봉인 시험셋 해시 `be1ed7a6…` · G061–G110 50문항 | 통과 |
| 후보 파일 `per_query['final']` 50문항 = 시험셋 50문항 | 통과 |
| 문항마다 질문 문장·정답·함정 라벨 = 봉인본 | 통과 (불일치 0) |
| Scope OFF/ON 각각 B2 재계산(CE-RRF@10) = 저장된 `B.cerrf` | 통과 (불일치 0) |

다음: S7 1회(`selfquery.py --v2 --input <후보 파일> --set final50=final`), L2 3회(사용자 PC, `--local --local-model qwen3.5:9b --only L2-LIST-PLAIN --input … --set final50=final --repeat-index 1~3`), `final_judge.py` 판정. 설정·기준은 본 문서와 A2 그대로.

## A6. 2차 입력 생성 규칙 — 2026-11-13 (2차 입력 생성 전)

| 항목 | 내용 |
|---|---|
| 감사 요청 원문 | 봉인 시험셋 G061–G110의 `query` 문장 하나 = 감사 요청 1건 (문장을 고치지 않음) |
| 실행 | main `7542894` 운영 로직(Action Item 추출 GPT-5.4-mini → Scope 보정 → request_text → 확정 전 게이트)을 문항당 1회. 감사관·세션 값은 고정 1개 |
| 성공 | Action Item이 정확히 1개이고 게이트 BLOCKING이 없으며 request_text가 있음 |
| 실패 (빼지 않음) | Action Item 0개(누락) · 2개 이상(과분할) · 게이트 BLOCKING · request_text 없음 → 그 문항은 검색 결과 없음으로 셈(Recall·MRR·nDCG 0, HN 0)하고 사유를 기록 |
| 함께 보고 | 실패 문항 수와 사유, 성공 문항만으로 계산한 값(참고) |
| Gold 정보 | 추출·Scope 보정에 Gold Scope·정답 라벨을 넣지 않음. Gold 질문은 원문으로만 씀 |

## A7. 1차 트랙 실행·판정 결과 — 2026-11-13

실행은 본 문서·A2·A5 설정 그대로, 오류 재실행 없음. 판정 코드 `final_judge.py`(A2 해시) 그대로.

| 단계 | 실행 | 결과 파일 |
|---|---|---|
| S7 | 클라우드 세션, 1회 (`selfquery.py --v2 --input <후보> --set final50=final`) | `reports/rag/results/final-v1-s7.json` |
| L2 | 사용자 PC(RTX 4070 Laptop, Ollama qwen3.5:9b), 3회, 회차당 호출 78·캐시 22·형식 오류 0·잘림 0, p50 2.0~2.2초 | `final-v1-l2-rep1~3.json` |
| 판정 | `final_judge.py` — 사전 확인 문제 0건 | `final-v1-judgment.json` |

**판정 (C1~C4, 2칸 = Scope OFF·ON, 비교 = 같은 시험셋 B0: Recall 1.00/1.00 · MRR 0.857/0.867 · HN 합계 74)**

| 후보 | C1 | C2 | C3 | C4 | 판정 |
|---|---|---|---|---|---|
| B2 | ✗ (0.98/0.98) | ✓ (0.872/0.882) | ✗ (75) | — | **미통과** |
| S7 | ✗ (0.98/0.98) | ✓ (0.872/0.882) | ✓ (70) | — | **미통과** |
| L2 | ✓ (1.00/1.00) | ✓ (0.914/0.919) | ✗ (82) | ✗ (감소폭 −8) | **미통과** |

→ 사전 등록 기준을 통과한 후보 없음. **운영 기준선 B0 유지.** 기준·후보·설정은 결과 확인 뒤 바꾸지 않았습니다.

참고(판정에 쓰지 않음)
- B2·S7의 정답 손실은 G100 1문항(정답 DOC-103이 B0 4위 → CE 재정렬 후 6위).
- L2: MRR +0.05(OFF 개선 10·악화 4, 부호검정 p 0.18 / ON p 0.27), HN +8. 3회 문항별 결과 동일.
- S7 결과 파일에 함께 계산된 "B0+S7"(S7 규칙을 B0에 적용)은 Recall 1.00/1.00·HN 68(35+33)이었으나 **사전 등록 후보가 아니므로 채택 근거로 쓰지 않음**. 다음 연구 과제로만 기록(새 시험셋·새 사전 등록 필요).
- 2차(운영 입력) 트랙은 A4·A6 그대로 별도 진행(보고용).

## A10. 2차 입력 파일 수령·확인 (G061 재시도 포함) — 2026-11-13 (2차 후보 생성 전)

> 번호 메모: `experiment/rag-final-candidates`의 addendum에는 최윤지 기록 A6~A9(이 브랜치의 A6·A7과 **내용이 다름**)이 있습니다.
> 두 브랜치에서 겹치지 않는 다음 번호로 A10을 씁니다. 두 기록을 합칠 때 A6·A7 번호 정리가 필요하며, 기존 기록 내용은 고치지 않습니다.

| 항목 | 값 |
|---|---|
| 생성 | 최윤지 (A4·A6 그대로 — 문항당 1회, 감사관·세션 고정) |
| 위치 | `experiment/rag-final-candidates` 커밋 `dede647`, `reports/rag/final-candidates/secondary/action-item-inputs-recovery.json` |
| **SHA-256** | **`314cdb9cb3436d6b2547036d19067a4ae5dc038b164046a042d85bd6eb177f3a`** (받은 파일로 다시 계산해 일치, 132,866 bytes) |
| 운영 코드 | `code_commit 7542894` (main, PR #161·#162 반영) · 실행 커밋 `951d730` · 실행기 `scripts/rag_final_step3c_recovery.py` (sha256 `fa48ab50…`) |
| 모델 | 요청 `gpt-5.4-mini` · 실제 snapshot `gpt-5.4-mini-2026-03-17` (50건 동일) · 프롬프트 `action-item-extraction/v2.1.1` · `METHOD_VERSION request-text/v2.1-original-span-ids` |
| 원문 | `raw-requests.json` (sha256 `8d10f0a9…`) — PR #163 데이터 파일(`c9328cf3…`)의 `query` 열. **50문항 원문이 A1 봉인 파일(`be1ed7a6…`)의 `query`와 글자 단위로 같음을 확인**(차이 0, 신예림 대조) |
| 외부 전송 | 질문 원문만 추출 모델로 전송. 문서 본문·Gold 정답·Scope 라벨은 전송·입력하지 않음 |
| 사용량 | 모델 호출 50회(문항당 1회, SDK 자동 재시도 0) · 입력 73,337 / 캐시 60,160 / 출력 4,371 토큰 · 추정 비용 $0.034 |

### 첫 실행 중단과 재시도 (본 문서 §7 — 인프라 오류만 같은 설정으로 재실행)

| 구분 | 내용 |
|---|---|
| 첫 실행 | `action-item-inputs.json` (sha256 `3c101f27…`, 실행 커밋 `f9098a6`) — G061 첫 호출에서 `APIConnectionError`(실행 환경 프록시)로 중단 `RUN_STOPPED_APIConnectionError`. G061 실패 1 · 미실행 49. 파일은 그대로 보존 |
| 재시도 등록 | 재시도 실행기를 실행 전에 커밋(`951d730`) |
| 재시도 범위 | G061 재시도 1회 + G062–G110 첫 실행(각 1회). 첫 실행에서 응답을 받은 문항은 없었으므로 결과를 보고 고른 재실행 아님 |
| 바뀐 것 | 실행 환경의 네트워크·권한만 (같은 PC, 같은 Python 환경·키 파일, 프록시 없음) |
| 바뀌지 않은 것 | 운영 코드 · 데이터 · 모델 · 프롬프트 · `METHOD_VERSION` · 원문 · 감사관·세션 값 · 고정 설정 |

### 결과 (A6 성공 기준: Action Item 정확히 1개 · 게이트 BLOCKING 없음 · request_text 있음)

성공 **46** · 실패 **4** · 미실행 0

| 문항 | Action Item 수 | 실패 사유 |
|---|---|---|
| G078 | 2 | 과분할(복수 Action Item) |
| G083 | 2 | 과분할 · 검색 게이트 BLOCKING(2건 모두) · request_text 없음 |
| G100 | 2 | 과분할 |
| G109 | 0 | 누락(Action Item 0개) |

- 실패 4문항은 A6 그대로 **빼지 않고** 모든 후보에서 검색 결과 없음(Recall·MRR·nDCG 0, HN 0)으로 셉니다. 성공 46문항만의 값은 참고로 함께 보고합니다.
- 실패를 HN 0으로 세므로 C3는 실패 문항에서 유리해 보일 수 있습니다. 실패는 모든 후보에 똑같이 적용되므로 후보 간 비교에는 영향이 없고, 해석할 때 성공 46문항 값을 함께 봅니다.
- 메모: G100은 1차에서 B2·S7이 정답을 놓친 문항입니다(A7). 2차에서는 입력 단계 실패라 후보 간 차이가 생기지 않습니다. 판정 규칙은 바꾸지 않습니다.

다음: 최윤지 2차 B0·B2 후보 생성(질문 = request_text, Scope = 추출 Scope 1칸, A4 후보 파일 형식) → 신예림 수령·해시 기록 → `final_judge.py` 2차 모드 추가와 1차 모드 회귀 확인 → S7 1회 · L2 3회 → 보고. 1차 판정(A7, B0 유지)은 바꾸지 않습니다.

## A11. 2차 후보 파일 수령·확인과 2차 판정 코드 — 2026-11-13 (2차 S7·L2 실행 전)

| 항목 | 값 |
|---|---|
| 생성 | 최윤지 — A10 고정 입력(`314cdb9c…`)으로 1회 실행. 검색 설정·코퍼스 지문 E16과 동일, 외부 API 호출 0, DB 쓰기·재색인 없음 |
| 위치 | `experiment/rag-final-candidates` 커밋 `36fc81d`, `reports/rag/final-candidates/secondary/secondary-candidates.json` (PR #164) · 실행 커밋 `a284eda` |
| **SHA-256** | **`4d1f9242bfdb698f2c78c7af9e6f3e339776299bda3d4b74833daa2f49193559`** (받은 파일로 다시 계산해 일치, 217,162 bytes) |
| 구성 | `per_query['secondary']` 50문항 · Scope 칸 `extracted` 1개 · B0 = `extracted.B.base`, B2 = `extracted.B.cerrf` · 추출 실패 4문항(G078·G083·G100·G109)은 `extracted = null`, 검색하지 않음 |
| 바뀌지 않은 파일 | 1차 후보 `05d50c88…`, A10 입력 `314cdb9c…`, 첫 실행 기록 `3c101f27…` (파일 안에 기록, 신예림 재계산 일치) |

### 판정 전 확인 (`final_judge.py` 2차 모드의 입력 검사 — S7·L2 결과 없이)

| 확인 | 결과 |
|---|---|
| 봉인 시험셋 `be1ed7a6…` · A10 입력 `314cdb9c…` 해시 | 통과 |
| 문항 50개 = G061–G110 | 통과 |
| `query` = A10 입력의 request_text (실패 4문항은 null) | 통과 (불일치 0) |
| `gold_query` = 봉인 질문 · 정답·함정 라벨 = 봉인본 | 통과 (불일치 0) |
| 추출 실패 여부 = A10 입력 | 통과 |
| 성공 46문항 B2 재계산(CE-RRF@10) = 저장 `B.cerrf` | 통과 |
| B0·B2 재계산 요약 = 후보 파일 요약 | 일치 — 50문항 기준 B0 Recall 0.92 · MRR 0.8017 · HN 29 / B2 0.92 · 0.8217 · 30 (후보 파일에 이미 있던 값) |

### 코드 변경 (2차 칸과 실패 행 처리만 — 규칙·프롬프트·모델 설정·지표 계산은 그대로)

| 파일 | 변경 | SHA-256 |
|---|---|---|
| `selfquery.py` | `--scopes` 옵션(기본 `off,on`) · `extracted = null` 행은 모든 변형에서 검색 결과 없음(지표 0, HN 0) | `db849ce7…` |
| `hn_llm_rerank.py` | `--scopes` 옵션(기본 `off,on`) · null 행은 LLM 호출 없이 결과 없음 | `09865341…` |
| `final_judge.py` | `--secondary-inputs` 옵션: A10 해시 확인 → 칸 `extracted`, 질문 대조 = request_text, `gold_query` = 봉인 질문, null 행 = 결과 없음, 성공 46문항 참고값 추가. 출력 `final-v1-secondary-judgment.json`. C3 설명 문구 "2칸" → "칸 수" | `6e1a4439…` |

판정 기준(C1~C4)은 1차와 같고, 2차는 칸이 1개라 "2칸 모두/합계"가 "extracted 1칸"이 됩니다. 2차 결과는 보고용이며 1차 판정(A7, B0 유지)을 바꾸지 않습니다.

### 1차 모드 회귀 확인 (변경 후)

| 확인 | 결과 |
|---|---|
| `final_judge.py --selftest` | PASS |
| S7 1차 재실행(`selfquery.py --v2 --input <1차 후보> --set final50=final`) vs `final-v1-s7.json` | 문항별·요약·조건 추출 모두 같음 — PASS |
| 1차 판정 재실행 vs `final-v1-judgment.json` | 바이트 단위 동일 — PASS |
| L2 흐름(`--dry-run`, LLM 호출 0) 1차 · 2차(`--scopes extracted`) | 둘 다 DRY-RUN PASS |
| 2차 판정 흐름(S7·L2 자리에 B2를 넣은 가짜 입력) | 문제 0건 · 성공 46 / 실패 4 인식 |
| 잘못된 입력 파일을 `--secondary-inputs`로 줌 | 해시 불일치로 실행 거부 — 의도대로 |

다음 (이 기록 커밋 후): S7 1회(클라우드) `selfquery.py --v2 --input <2차 후보> --set final50=secondary --scopes extracted --out reports/rag/results/final-v1-secondary-s7.json`, L2 3회(사용자 PC, 1차와 같은 모델·설정) `hn_llm_rerank.py --local --local-model qwen3.5:9b --only L2-LIST-PLAIN --input <2차 후보> --set final50=secondary --scopes extracted --repeat-index N --out reports/rag/results/final-v1-secondary-l2-repN.json`, 그다음 `final_judge.py --secondary-inputs <A10 입력> --set-key secondary …`. 오류 재실행은 본 문서 §7 범위에서만.

## A12. 2차 트랙 실행·판정 결과 (보고용) — 2026-11-13

실행은 A11 코드(`b5982c8`)·설정 그대로. 판정 코드 `final_judge.py --secondary-inputs`(A11 해시) 그대로. 1차 판정(A7, B0 유지)은 바꾸지 않습니다.

| 단계 | 실행 | 결과 파일 |
|---|---|---|
| S7 | 클라우드 세션, 1회 (`selfquery.py --v2 --input <2차 후보> --set final50=secondary --scopes extracted`) | `final-v1-secondary-s7.json` |
| L2 | 사용자 PC(1차 L2와 같은 폴더 `Desktop\auditflow-ai`·같은 `.venv`·같은 본문 텍스트 캐시 109개), 3회, 형식 오류 0 | `final-v1-secondary-l2-rep1~3.json` (sha256 `e1d8ae28…` · `a8b989ad…` · `b97ecdf5…`) |
| 판정 | 문제 0건 · 성공 46 / 실패 4 인식 | `final-v1-secondary-judgment.json` |

### 실행 중 있었던 일 (사실 기록)

- **L2 첫 시도 중단:** PC의 다른 폴더(`auditflow-ai-rr`)에서 시스템 Python으로 실행 → `openpyxl` 없음 오류로 **문서 메타데이터를 읽기 전, LLM 호출·결과 파일 생성 전에** 중단. 1차 L2를 실행한 폴더·환경을 PowerShell 기록으로 확인해 그 폴더에서 다시 실행(본 문서 §7 — 인프라 오류, 같은 설정).
- **L2 응답 캐시 재사용:** 3회 모두 `calls 0 · cache_hits 46`. 캐시 키 = 모델 + 시스템 프롬프트 + 질문 전체 프롬프트(질문·기준일·후보 10개 본문) + 회차 태그 → 1차와 **완전히 같은 프롬프트**가 있을 때만 재사용됨. 확인 결과 성공 46문항 모두 ① request_text = 봉인 Gold 질문(글자 단위 동일) ② 추출 Scope로 만든 B2 상위 10개 = 1차 Scope OFF 또는 ON 상위 10개. 따라서 2차 L2는 같은 입력에 대한 1차 회차별 응답의 재사용이며, 2차의 L2 **호출 지연은 측정되지 않았습니다**. 새 호출로 다시 확인하지 않았습니다(필요하면 회차 태그를 바꾼 새 등록으로만).
- **S7 효과 없음:** 성공 46문항 모두 S7 상위 5개 = B2 상위 5개. 질문에서 조건을 뽑은 문항은 26개였으나 순위 변화 0 — 추출 Scope로 이미 범위가 걸린 상태(1차 Scope ON과 같은 상황).

### 판정 (extracted 1칸, 비교 = 같은 2차 입력의 B0: Recall 0.92 · MRR 0.8017 · HN 29, 실패 4문항 = 결과 없음)

| 후보 | Recall@5 | MRR@5 | HN | C1 | C2 | C3 | C4 | 판정 |
|---|---|---|---|---|---|---|---|---|
| B2 | 0.92 | 0.8217 | 30 | ✓ | ✓ | ✗ | — | **미통과** |
| S7 | 0.92 | 0.8217 | 30 | ✓ | ✓ | ✗ | — | **미통과** |
| L2 | 0.92 (3회) | 0.8490 | 33 (3회 동일) | ✓ | ✓ | ✗ | ✗ (감소폭 −4) | **미통과** |

→ 2차(운영 입력)에서도 기준을 통과한 후보 없음. 1차 결론(B0 유지)과 같은 방향입니다.

참고(판정에 쓰지 않음)
- 성공 46문항만: B0 Recall 1.00 · MRR 0.8714 · HN 29 / B2·S7 1.00 · 0.8931 · 30 / L2 1.00 · 0.9228 · 33.
- B0 대비 문항별: B2·S7 MRR 개선 5 · 악화 1(부호검정 p 0.22), HN 개선 1 · 악화 2. L2 MRR 개선 8 · 악화 3(p 0.23), HN 개선 1 · 악화 5(p 0.22).
- 실패 4문항(G078·G083·G100·G109)은 모든 후보에서 결과 없음이라 후보 간 차이를 만들지 않음. G100(1차에서 B2·S7이 정답을 놓친 문항)이 실패로 빠져 2차에서는 B2·S7의 C1이 통과했습니다.
- 이번 시험셋에서 운영 입력은 사실상 1차 입력과 같았습니다(request_text = 원문, 추출 Scope는 1차 OFF/ON 중 하나와 같은 후보). 2차는 "운영 입력 경로의 실패(4/50) 영향"을 보여 주는 의미가 큽니다.
