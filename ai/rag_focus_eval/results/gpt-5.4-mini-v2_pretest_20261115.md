# GPT-5.4-mini `document-focus-v2` 사전 테스트 (실제 API, 2026-11-15)

> SIMULATION / NOT FOR REGULATORY USE. 백업 브랜치 `backup/gpt-document-focus` (PR #178, DO NOT MERGE).
> 외부 전송: [예외 기록](../EXTERNAL_TRANSFER_EXCEPTION.md) 2회차 범위. **사전 테스트에서 설계 문제가 나와 전체 실행 전에 멈췄습니다.**

| 항목 | 값 |
|---|---|
| 대상 | G049 (Action Item 1건) · Top 5 문서 5건 — 라벨 쌍 1개(DOC-023) |
| 프롬프트·스키마 | `document-focus-v2` / `b8d16571fee7f4f7` (커밋 `5e3fee2`) |
| 응답 모델 | `gpt-5.4-mini-2026-03-17` (5건 모두) |
| 실제 호출 | 5건 · 출력 잘림·거부·API 오류·잘못된 JSON 0건 |
| 토큰 | 입력 19,288 (문서당 3,858) · 출력 525 (문서당 105) |
| 비용 (usage × $0.75/$4.50 per 1M) | **$0.0168** |
| 지연 | 문서당 p50 2.68s · max 3.19s · Top 5(동시 5) 3.20s |

## 결과

| 문서 | 근거 줄 | 결과 | Gold |
|---|---|---|---|
| DOC-022 | L77·78·84·86 | `UNVERIFIED / EVIDENCE_SPANS_SECTIONS` | 라벨 없음 |
| DOC-002 | L31·36·40·48·49 | `UNVERIFIED / EVIDENCE_SPANS_SECTIONS` | 라벨 없음 |
| DOC-001 | L32·34·95 | `UNVERIFIED / EVIDENCE_SPANS_SECTIONS` | 라벨 없음 |
| DOC-021 | L6·8·137·141·143·144 | `UNVERIFIED / EVIDENCE_SPANS_SECTIONS` | 라벨 없음 |
| DOC-023 | L76·82·83·88·89 | `UNVERIFIED / EVIDENCE_SPANS_SECTIONS` | 근거 일치(Gold 인용과 20자 이상) |

- 화면 출력 0건. 줄 번호는 모두 실제 문서 줄로 풀렸고, 요약의 날짜는 고른 근거 줄에 있는 값이었습니다(사람 검토 아님 — 자동 대조).
- 원인: v2는 소제목 목록을 숨겨 모델이 **소제목 경계를 볼 수 없었고**, 질문(단계별 승인 일자)의 답이 여러 소제목에 흩어져 있어
  모델이 여러 소제목의 줄을 함께 골랐습니다. 검증기는 "소제목 출처 1개" 요구대로 거부했습니다(정상 차단).
- 조치: `document-focus-v2.1`(본문에 번호 없는 소제목 경계 표시 + 한 소제목 안에서만 고르기 + 답의 범위 FULL/PARTIAL). 검증 규칙은 그대로.

## v1 · v2 · v2.1 구분

| 지표 (분모) | v1 (실제 190건) | v2 (실제 5건, 사전 테스트) | v2.1 |
|---|---|---|---|
| Evidence Localization (라벨 43쌍) | 33/43 (v1 인용 vs Gold 인용, 오프라인) | 1/1 (라벨 쌍 1개뿐) | **미측정** |
| 소제목 라벨 일치 corrected (43쌍, 검증 전) | 34/43 — 모델이 고른 소제목 | 측정 불가 (근거가 여러 소제목) | 미측정 |
| 화면 기준 Section@1 corrected (43쌍) | 23/43 | 0/1 | 미측정 |
| 검증 통과 문서 | 67/190 | 0/5 | 미측정 |
| 요약 Groundedness·Relevance·Completeness·식별자·출처 일치 | 미측정 | UNREVIEWED | 미측정 |
| 비용 | $0.5816 | $0.0168 | — |

v1은 소제목 선택 방식, v2·v2.1은 근거 우선 방식이라 "소제목 라벨 일치"의 정의가 다릅니다. 같은 정의·분모인 지표만 직접 비교합니다.
