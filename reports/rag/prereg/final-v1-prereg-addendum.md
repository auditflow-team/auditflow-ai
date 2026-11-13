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
