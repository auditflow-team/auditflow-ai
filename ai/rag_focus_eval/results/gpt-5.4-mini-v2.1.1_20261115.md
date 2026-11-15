# GPT-5.4-mini `document-focus-v2.1.1` — 실제 API 평가 (2026-11-15)

> SIMULATION / NOT FOR REGULATORY USE. 백업 브랜치 `backup/gpt-document-focus` (PR #178, DO NOT MERGE).
> **실제 OpenAI API 호출 결과**입니다. 외부 전송은 [예외 기록](../EXTERNAL_TRANSFER_EXCEPTION.md) 3회차 범위 안에서만 했습니다.
> **요약 품질(Groundedness·Relevance·Completeness·Identifier Accuracy·Source Consistency)은 사람 검토 전 — 미측정**입니다.
> 아래 "자동" 지표는 시스템 대조이며 사람 판정이 아닙니다.

## 실행 조건

| 항목 | 값 |
|---|---|
| 코드 | 커밋 `650559b` — 프롬프트 `document-focus-v2.1.1`, 스키마 지문 `664572c116051af3` |
| 평가 입력 | `focus_eval_input_v1.json` sha256 `f8adf0d0…ff1` — Action Item 38건 × Top 5 = 190문서, 라벨 43쌍(strict 34) |
| Gold 근거 인용 | `focus_eval_gold_quotes_v1.json` sha256 `a0be46ba…` (기존 Gold Set 인용 그대로, 43쌍) |
| 코퍼스 | `BAAI/bge-m3@5617a9f6…:975037032d992290` / `structure-v1-800`, 지문 `3757c0d7c4ec6ae44f2c224739ea54f8` |
| 모델 | 요청 `gpt-5.4-mini` → 응답 `gpt-5.4-mini-2026-03-17` (190건 모두) |
| 호출 | 문서당 1회, 재시도 0, `temperature 0`, 출력 상한 400, 동시 5. 출력 잘림·거부·API 오류·잘못된 JSON **0건** |

## 사전 테스트 경과 (실제 API, 모두 보존 — [STORAGE_MANIFEST](STORAGE_MANIFEST.md))

| 버전 | 대상 | SPANS | 화면 | 비고 | 비용 |
|---|---|---|---|---|---|
| v2 | G049 5건 | 5 | 0 | 모델이 소제목 경계를 볼 수 없음 | $0.0168 |
| v2.1 | G049 5건 | 4 | 1 | 경계는 파서와 일치, 모델이 '다 답하기'를 앞세워 섞음 | $0.0183 |
| v2.1.1 | G049 5건 | 1 | 2 | 기준 줄 먼저 + 같은 경계 안에서만 + 끝 알림. 남은 2건은 요약이 다른 소제목 값을 써서 차단 | $0.0184 |
| v2.1.2 | G049 5건 | 4 | 1 | 더 나빠져 **되돌림** | $0.0191 |
| v2.1.1 | G054·G056 10건 | 1 | 4 | 다른 유형 확인 | $0.0328 |

G049(단계별 승인일 — 답이 여러 소제목에 흩어짐)는 문구 수정만으로 안정되지 않아, 같은 문항에 더 맞추지 않고 v2.1.1로 전체 실행했습니다.

## 소제목 출처·근거 (라벨 43쌍, 자동)

| 지표 (분모) | v1 (`32d3395`, 소제목 먼저) | **v2.1.1 (근거 먼저)** |
|---|---|---|
| Evidence Localization — 근거가 Gold 근거 인용과 일치 (43) | 35/43 (0.814)¹ | **36/43 (0.837)** |
| 근거가 속한 소제목 = Gold (검증 전) (43) | — (정의 다름²) | 32/43 (0.744) |
| 모델이 고른 소제목 = Gold (검증 전) (43) | 34/43 (0.791) | — (v2.1.1은 소제목을 고르지 않음) |
| 화면 기준 Section@1 corrected — 검증 통과 + 출처 정답 (43) | 23/43 (0.535) | **21/43 (0.488)** |
| 화면 기준 Section@1 strict (34) | 16/34 (0.471) | 16/34 (0.471) |
| 화면 기준 출처 정답 + 근거 일치 (43) | 22/43 | 21/43 |
| Hybrid 청크 순위 기준선 @1 (43) | 0.558 | 0.558 |

¹ 짧은 표 행 근거를 놓치던 채점 버그를 고친 뒤 다시 계산(전에는 33/43). ² v1의 "소제목 선택"과 v2.1.1의 "근거가 속한 소제목"은 처리 방식이 달라 직접 비교하지 않습니다.

- **소제목 역매핑 거부**: 모델이 FOUND를 낸 148건 중 14건(9.5%) — `EVIDENCE_SPANS_SECTIONS` 12, `INVALID_EVIDENCE` 2. 역매핑 자체는 결정적(근거 줄 → 파서 소제목)이며 잘못된 소제목을 돌려준 경우는 없습니다.
- 검증 전 근거 소제목(32/43)과 화면 기준(21/43)의 차이 11쌍은 **검증기 차단**(LOW_OVERLAP 9, UNSUPPORTED_FACT 2)입니다.

## 검증 결과 (190문서, 자동)

| 상태 | 건수 |
|---|---|
| ANSWERED (화면 표시) | 84 (PARTIAL 1) |
| NO_EVIDENCE (모델 NOT_FOUND) | 42 |
| UNVERIFIED | 64 — `LOW_OVERLAP` 32 · `UNSUPPORTED_FACT` 18 · `EVIDENCE_SPANS_SECTIONS` 12 · `INVALID_EVIDENCE` 2 |

검증 통과율 = 84/148 = **0.568** (v1 67/119 = 0.563 — 분모 정의는 같음: ANSWERED/(ANSWERED+UNVERIFIED)).
식별자 보존(자동, 참고): 근거 줄의 숫자·코드 중 요약에 남은 비율 0.711.

## 실패 사례 (라벨 22쌍, 자동 분류 + 근거 원문 대조)

| 분류 | 쌍 | 항목 |
|---|---|---|
| 근거 탐색 실패 — 일반 절차·제목 비슷한 소제목 | 5 | G049 DOC-023(→8. 검토·승인), G054 DOC-073(→5. 효과성 확인 및 종결 기준), G058 DOC-033(→8. 검토·승인), G088#2 DOC-002(→4. 예외·종결·기록 관리), G109 DOC-105(→4. 파일럿 작업 계획 — 라벨 모호 의심) |
| 근거 탐색 실패 + 검증 차단 | 2 | G085 DOC-003(→1. 목적·적용 범위·원칙, UNSUPPORTED_FACT), G088#1 DOC-002(→4., LOW_OVERLAP) |
| 근거는 Gold와 일치, 소제목이 Gold와 다름 | 1 | G055 DOC-072 — 3.2와 4.2에 같은 문장이 있음 (라벨 모호, v1과 같음) |
| 역매핑 거부 (근거가 여러 소제목) | 3 | G052 DOC-058, G090 DOC-041, G094 DOC-064 |
| **정답 소제목·근거인데 검증 차단 — LOW_OVERLAP (오탐 의심, 사람 검토 필요)** | 9 | G051 DOC-058, G056 DOC-094, G088#1 DOC-001, G092 DOC-062, G097 DOC-070, G104 DOC-107·DOC-091, G105 DOC-095, G110 DOC-057 |
| 정답 소제목·근거인데 검증 차단 — UNSUPPORTED_FACT (정상 차단) | 2 | G057 DOC-106·DOC-104 — 요약의 `RM-17`이 근거 줄에 없고 질문에서 옴 |

LOW_OVERLAP 9쌍은 대부분 짧은 표 행(예: `2 AC-2507-T02 6.3 99.0 1.7`) 근거에 "~는 …였습니다" 문장을 붙인 요약이라 글자 겹침이 낮습니다.
요약의 숫자는 모두 근거 줄에 있지만, **표 머리글(pH·함량·수분 등)이 근거 줄에 없는데 요약이 열 이름을 붙인 경우(G051·G092)**와
**근거 표기(사용·회수·폐기)를 질문 표기(양품·불량·잔량)로 바꾼 경우(G104 DOC-107)**가 있어, 오탐인지는 사람이 판정해야 합니다.

## 지정 사례 (G049·G054·G088·G099·G101)

| 쌍 | v1 | v2.1.1 |
|---|---|---|
| G049 DOC-023 | 소제목·근거 실패 | **여전히 실패** — 8. 검토·승인 표 행(날짜 1개) 선택. 정답 2.의 날짜 4개 문장은 고르지 않음 |
| G054 DOC-073 | 실패 (5. 일반 기준) | **여전히 실패** — 같은 5. 일반 기준. 사건 고유 기준(3.3)을 고르지 않음 |
| G088#1 DOC-001 | 소제목·근거 성공, 화면 LOW_OVERLAP | 근거 성공(머리말), 화면 **LOW_OVERLAP 차단** (오탐 의심) |
| G088#1 DOC-002 | 실패 | 실패 (4. 예외·종결·기록 관리) |
| G088#2 DOC-001 | 실패 (12. 개정 이력) | **개선 — 화면 정답** (머리말, 근거 일치) |
| G088#2 DOC-002 | 소제목·근거 성공(화면 아님) | **악화** — 4. 예외·종결·기록 관리 |
| G099 DOC-102 | 실패 (5. 일반 기준) | **개선 — 화면 정답** (3.3, 근거 일치) |
| G101 DOC-101 | 실패 (5. 일반 기준) | **개선 — 화면 정답** (3.3, 근거 일치) |

## 지연·토큰·비용 (실측)

| 항목 | 값 |
|---|---|
| 문서당 지연 | p50 0.85s · p95 1.20s · max 2.09s |
| Top 5 한 화면(동시 5) | p50 1.05s · p95 1.35s · max 2.10s (v1: 1.57s / 2.21s) |
| 토큰 (전체 190) | 입력 723,246 (문서당 3,807) · 출력 11,934 (문서당 63) |
| 비용 (usage × $0.75/$4.50 per 1M) | 전체 **$0.5961** · 사전 테스트 합계 $0.1054 · **2·3회차 누적 $0.7015** (상한 $2) |
| 실제 API 호출 (2·3회차) | 220건 (사전 30 + 전체 190) |

## 요약 품질 — 사람 검토 상태

- 검토표: `storage/rag/focus/gpt_v2_1_1_full_review_20261115.csv` (190행, SHA-256은 [STORAGE_MANIFEST](STORAGE_MANIFEST.md)). Git에 올리지 않음.
- 사람 칸 6개 × 190행 = **1,140칸 모두 `UNREVIEWED`** → Groundedness·Relevance·Completeness·Identifier Accuracy·Source Consistency·검증기 판정 **미측정**.
- 검토 후 `python -m rag_focus_eval.cli review <csv>`로 계산 (PASS/FAIL로 채운 칸만 분모).

## 판단

- **근거 탐색은 v1보다 조금 나음**(36 vs 35/43), Top 5 지연은 더 짧음, 비용은 비슷.
- **화면 기준 정답률은 v1보다 낮음**(21 vs 23/43) — 주로 LOW_OVERLAP 차단 9쌍(오탐 의심)과 역매핑 거부 3쌍. 기준선 0.558보다 낮음.
- 여전히 남은 모델 문제: 일반 절차 소제목 선호(G054·G049·G058 유형), 답이 흩어진 질문에서 여러 소제목 선택.
- **운영 적용은 아직 이르다**: 요약 품질이 사람 검토 전이고, LOW_OVERLAP 오탐 여부를 확인해야 검증기 보정 여부를 정할 수 있습니다.

## 재현

```bash
# 로컬 E2E 백엔드 컨테이너 안 (코드 오버레이 /tmp/focusv2 = 이미지 rag_service + 이 브랜치의 document_focus.py·openai_backend.py·rag_focus_eval)
docker exec -w /app/backend -e PYTHONPATH=/tmp/focusv2:/app/ai:/app/backend \
  -e EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved -e EVIDENCE_FOCUS_OPENAI_MODEL=gpt-5.4-mini auditflow-e2e-backend-1 \
  python -m rag_focus_eval.cli run --backend openai --input /tmp/focusv2/rag_focus_eval/data/focus_eval_input_v1.json \
  --gold-quotes /tmp/focusv2/rag_focus_eval/data/focus_eval_gold_quotes_v1.json --out /tmp/focusv2/out/gpt_v2_1_1_full.json \
  --review-csv /tmp/focusv2/out/gpt_v2_1_1_full_review.csv --label gpt-5.4-mini-v2.1.1 --price-in 0.75 --price-out 4.5 --budget-usd 1.89
```
승인 스위치는 위 프로세스에만 줬습니다. 다시 실행하려면 새 팀 동의(또는 §0-3 개정)가 필요합니다.
