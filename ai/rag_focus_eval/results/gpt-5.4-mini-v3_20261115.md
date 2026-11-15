# GPT-5.4-mini `document-focus-v3` (검증기 v3.1) — 실제 API 평가 (2026-11-15)

> SIMULATION / NOT FOR REGULATORY USE. 브랜치 `backup/gpt-document-focus-v3` (Draft PR #180, DO NOT MERGE). 기준선 v2.1.1: PR #178.
> **실제 OpenAI API 호출 결과**입니다. 외부 전송은 [예외 기록](../EXTERNAL_TRANSFER_EXCEPTION.md) 4회차 범위 안에서만 했습니다.
> **요약 품질(Groundedness·Relevance·Completeness·Identifier Accuracy·Source Consistency)은 사람 검토 전 — 미측정.**
> 아래 지표는 모두 시스템 자동 대조이며 사람 판정이 아닙니다.

## 실행 조건

| 항목 | 값 |
|---|---|
| 코드 | 커밋 `2b98aae` — 프롬프트 `document-focus-v3`, 검증기 `focus-validator-v3.1`, 스키마 지문 `4d555191ffa66912` |
| 평가 입력 | `focus_eval_input_v1.json` sha256 `f8adf0d0…ff1` — 38건 × Top 5 = 190문서, 라벨 43쌍(strict 34) |
| Gold | 근거 인용 `focus_eval_gold_quotes_v1.json`(`a0be46ba…`), 근거 페이지 `focus_eval_gold_pages_v1.json`(`8f2dded9…`) — 기존 Gold Set 그대로 |
| 코퍼스 | `…:975037032d992290` / `structure-v1-800`, 지문 `3757c0d7c4ec6ae44f2c224739ea54f8` |
| 모델 | 요청 `gpt-5.4-mini` → 응답 `gpt-5.4-mini-2026-03-17` (215건 모두) · 문서당 1회 · 재시도 0 · 출력 상한 1,000 (최대 사용 436) · 동시 5 |

## 실행 경과 (실제 API, 결과 모두 보존 — [STORAGE_MANIFEST](STORAGE_MANIFEST.md))

| 단계 | 대상 | 결과 | 비용 |
|---|---|---|---|
| 사전 평가, 검증기 v3 | G049·G054·G088×2·G104 (25문서) | 화면 6, 화면 출처 정답 1/9, Gold 근거 8/9. 손실은 검증: 근거 줄 상한(8) 초과 5, 소문자 id 1, 모델 PARTIAL을 서버가 FULL로 올린 1(G088#1 DOC-021 — 다른 문서의 '이전 개정본' 서술) | $0.0997 |
| 사전 평가, 검증기 v3.1 | 같은 25문서 | 화면 9, 화면 출처 정답 3/9, G088#1 DOC-021 차단 | $0.1003 |
| **전체, 검증기 v3.1** | 190문서 | 아래 | **$0.7040** |
| 4회차 합계 | 215 호출 | | **$0.9040** (상한 $2) |

## 근거 탐색·출처 (라벨 43쌍, 자동)

| 지표 | v2.1.1 (소제목 1개) | **v3 · 검증기 v3.1** | 비교 가능? |
|---|---|---|---|
| Gold 근거 커버리지 (검증 전, 근거 줄이 Gold 인용과 일치) | 36/43 | **41/43 (0.953)** | 같은 규칙 ✔ |
| 근거 줄 정밀도 (근거 줄 중 Gold 인용과 일치, 평균 — 근사) | — | 0.656 | v3 신규 |
| 근거 소제목에 Gold 소제목 포함 (검증 전) | 32/43 (단일) | 41/43 | 정의 다름 (v3는 복수) |
| **화면 출처에 Gold 소제목 포함** corrected / strict | 21/43 · 16/34 (출처=Gold) | **28/43 (0.651) · 22/34 (0.647)** | 정의 다름 — v3는 출처가 평균 1.77개 |
| 화면 출처 정밀도 (출처 중 Gold 소제목 비율, 평균) | (1개라 0 또는 1) | 0.707 | — |
| 화면 출처 페이지에 Gold 페이지 포함 | — | 28/43 | v3 신규 |
| 화면 정답(자동): 출처에 Gold + 화면 근거가 Gold 인용과 일치 | 21/43 | **27/43 (0.628)** | 정의 다름(복수 출처) — 둘 다 맞은 쌍 14, v3만 13, v2.1.1만 7 |

## 검증 (190문서, 자동)

| 항목 | v2.1.1 | v3 · v3.1 |
|---|---|---|
| 화면 표시 / 근거 없음 / 검증 차단 | 84 / 42 / 64 | **73 / 78 / 39** |
| 검증 통과율 ANSWERED/(ANSWERED+UNVERIFIED) | 84/148 (0.568) | **73/112 (0.652)** |
| 차단 사유 | LOW_OVERLAP 32 · UNSUPPORTED_FACT 18 · SPANS 12 · INVALID_EVIDENCE 2 | QUESTION_LABEL 13 · LINK_MISMATCH 8 · UNSUPPORTED_FACT 8 · LOW_SUPPORT 6 · INVALID_REQUIREMENTS 2 · UNSUPPORTED_LABEL 1 · INVALID_SUMMARY 1 |
| 문장 검사에서 막힌 문서(근거 없는 숫자·라벨·열·서술 자동 검출) | — | 28/112 |
| 요청 항목 충족(모델이 나눈 요구사항 중 근거 찾음, 평균) | — | 0.546 |
| 일부 답변(PARTIAL) 화면 표시 / 모델 FULL 과신고 | — | 13 / 0 |

## 실패 사례 (라벨 16쌍, 근거 원문 대조 — 최종 판정은 사람 검토 `REVIEW_REQUIRED`)

| 분류 | 쌍 |
|---|---|
| 근거는 찾았는데 차단 — **정상 차단으로 보임** | G104 DOC-107·DOC-091 (질문 라벨 양품·불량·잔량을 근거 숫자에 붙임), G057 DOC-106 (`RM-17`이 문장의 근거 줄에 없음), G100 DOC-103 (문장-요구사항 연결 오류) |
| 근거는 찾았는데 차단 — **과차단 의심 (QUESTION_LABEL)** | G056 DOC-094 "실측값"(머리글은 "결과"), G086 DOC-004 "지표값"(근거 "기능지표"), G107 DOC-097 "날짜", G088#1·#2 DOC-002 "개정본·현행본"(DOC-002가 현행본이라 날짜는 맞음), G059 DOC-032 "그 **전에**"(기능어를 라벨로 오인) |
| 근거는 찾았는데 차단 — **과차단 의심 (LOW_SUPPORT, 낱말 분리 한계)** | G094 DOC-064 "붙어", G095 DOC-065 "같은" |
| 근거 탐색 실패 | G054 DOC-073 — 사건 고유 기준(3.3) 대신 일반 기준(5.)을 근거로 고름 (v1·v2.1.1과 같은 오류) |
| 표시됐지만 출처에 Gold 소제목 없음 | G058 DOC-033 (8·9·10 소제목만), G087 DOC-006 (3.만 — 근거 줄에는 Gold 1.도 있었으나 요약 문장이 쓰지 않음) |
| 출처는 맞지만 화면 근거가 Gold 인용과 다름 | G099 DOC-102 |

## 지정 사례

| 쌍 | v2.1.1 | v3 · v3.1 |
|---|---|---|
| G049 DOC-023 | 실패 | **화면 정답** (출처 5개, 근거 일치) — 출처가 많아 정밀도 낮음 |
| G054 DOC-073 | 실패 | 실패 (근거 탐색 — 일반 기준 선택) |
| G088#1 DOC-001 | LOW_OVERLAP 차단 | **화면 정답** |
| G088#1 DOC-002 | 실패 | 근거 찾음, QUESTION_LABEL 차단 (과차단 의심) |
| G088#2 DOC-001 | 화면 정답 | 화면 정답 |
| G088#2 DOC-002 | 실패 | 근거 찾음, QUESTION_LABEL 차단 (과차단 의심) |
| G099 DOC-102 | 화면 정답 | 출처 정답, 화면 근거는 Gold 인용과 다름 |
| G101 DOC-101 | 화면 정답 | 화면 정답 |
| G104 DOC-104 | 화면 정답 | 화면 정답 (근거의 실제 라벨 '불량·폐기', '공정 잔량·샘플' 그대로 사용) |
| G104 DOC-107·DOC-091 | LOW_OVERLAP 차단 | **QUESTION_LABEL 정상 차단** (질문 라벨 붙이기) |

## 환각

- **자동 검출(차단됨):** 근거 없는 숫자·식별자 8, 질문 라벨·근거 없는 라벨 14, 연결 오류 8, 근거 없는 서술 6. 사전 평가에서 v3 검증기가 통과시킨 다른 문서의 '이전 개정본' 서술(G088#1 DOC-021)은 v3.1에서 차단.
- **화면에 나간 73건의 환각 여부: 미측정** — 사람 검토표(아래) 전. 자동 검사는 숫자·라벨·표 열·낱말만 보며 의미 왜곡(예: 원문의 '작성자'를 '수행자'로)은 낱말 근거율로 일부만 잡습니다.

## 지연·토큰·비용 (실측)

| 항목 | v2.1.1 | v3 · v3.1 |
|---|---|---|
| 문서당 지연 p50 / p95 | 0.85s / 1.20s | 1.09s / 1.81s |
| Top 5 한 화면 p50 / p95 | 1.05s / 1.35s | 1.44s / 2.09s |
| 토큰 (190) 입력 / 출력 | 723,246 / 11,934 | 764,856 / 28,966 (문서당 4,026 / 152) |
| 비용 (190, usage × $0.75/$4.50 per 1M) | $0.5961 | $0.7040 |

## 요약 품질 — 사람 검토 상태

검토표 `storage/rag/focus/gpt_v3_full_review_20261115.csv` (190행, 우선순위 P1 12·P2 31·P3 43·P4 26·P5 78, Git 밖). 사람 칸 6개 × 190 = **1,140칸 모두 UNREVIEWED** → Groundedness·Relevance·Completeness·Identifier Accuracy·Source Consistency·검증기 판정 **미측정**.

## 판단·다음 단계

- **근거 탐색은 뚜렷이 나아짐**(Gold 근거 41/43). 출처 목록에 Gold 소제목이 들어간 비율 28/43, 자동 화면 정답 27/43 (v2.1.1 21/43 — 정의 차이 주의).
- **남은 손실은 주로 QUESTION_LABEL 과차단 6쌍·낱말 분리 2쌍** — 보정 후보: "질문에만 있는 라벨이 서로 다른 숫자 2개 이상에 붙을 때만 차단"(G104 유형 유지), 기능어('전에') 제외. 같은 190 결과로 바로 조정하면 과적합이 되므로 **이번 실측에는 적용하지 않았고**, 저장된 원출력으로 재호출 없이 다시 채점할 수 있습니다.
- 출처가 많아지는 문서(G049 DOC-023 5개)는 화면이 복잡해질 수 있음 — 출처 정밀도 0.707.
- 운영 적용 전 필요: P1·P2(Gold 43쌍) 사람 검토, QUESTION_LABEL 보정의 오프라인 비교(변형 반례 포함), Qwen에서 v3 출력 길이(`num_predict 512`) 확인.

## 재현

```bash
docker exec -w /app/backend -e PYTHONPATH=/tmp/focusv3:/app/ai:/app/backend \
  -e EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved -e EVIDENCE_FOCUS_OPENAI_MODEL=gpt-5.4-mini auditflow-e2e-backend-1 \
  python -m rag_focus_eval.cli run --backend openai --input /tmp/focusv3/rag_focus_eval/data/focus_eval_input_v1.json \
  --out /tmp/focusv3/out/gpt_v3_full.json --review-csv /tmp/focusv3/out/gpt_v3_full_review.csv --label gpt-5.4-mini-v3-val3.1 \
  --price-in 0.75 --price-out 4.5 --budget-usd 1.80 --chars-per-token 1.5
```
(`/tmp/focusv3` = 이미지의 rag_service + 이 브랜치의 `document_focus.py`·`focus_checks.py`·`openai_backend.py`·`rag_focus_eval`.) 다시 실행하려면 새 팀 동의가 필요합니다.
