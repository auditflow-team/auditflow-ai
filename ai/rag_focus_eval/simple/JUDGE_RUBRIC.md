# 요약 판정 기준 — Document Focus Simple (동결: 2026-11-15, v1)

> SIMULATION / NOT FOR REGULATORY USE. 요약이 표시된 문서(`status=SUMMARY`)마다 1행 (`cli_simple judge-sheet`).
> 반드시 **원본 PDF 페이지 원문**과 대조합니다. 확실하지 않으면 REVIEW_REQUIRED. 판정자를 `judge` 칸에 적고, 사람 검토가 아니면 사람 검토로 표시하지 않습니다.
> GPT·Qwen에 같은 기준을 씁니다. **정답(Gold) 문서가 아니라는 이유만으로 FAIL하지 않습니다.** 역할 분류는 판정하지 않습니다.

| 기준 | PASS 조건 |
|---|---|
| fact_accuracy | 모든 문장의 사실이 원문에 있음 (값·단위·날짜·상태·부정 표현 동일, 없는 관계·인과·승인을 만들지 않음, 질문 표현을 원문 값에 붙이지 않음) |
| relevance | 요약이 요청과 관련된 내용임 (직접 답이 아니어도 관련 내용이면 PASS. 요청과 무관한 내용만이면 FAIL) |
| target_attribution | 다른 사건·CAPA·제품·Lot·시험·문서·개정의 내용이면 그 대상임이 문장에서 드러남. 다른 대상의 값을 요청 대상의 값처럼 쓰면 FAIL. 같은 대상이면 NA |
| value_type | 실제값·측정값 ↔ 기준값·목표값·설정값·예시값 ↔ 계획, 빈 체크박스 ↔ 선택 결과, 구버전 ↔ 현행을 바꾸지 않음. 해당 값이 없으면 NA |
| source_accuracy | 문장별 출처(소제목·페이지)가 그 문장의 근거 위치와 맞음 |

- `final`: 해당 기준이 모두 PASS(또는 NA)면 PASS, 하나라도 명확한 오류면 FAIL, 판단할 수 없으면 REVIEW_REQUIRED.
- 요약이 일부만(partial) 표시돼 요청의 핵심 사실이 빠진 것은 `error_type`에 "누락"으로 적되, 표시된 문장이 정확하면 final은 PASS (누락은 자동 지표의 미요약·부분 요약으로 셈).
- 관련 내용 라벨(관련 있음/없음)은 `v4/data/role_labels_claude_v1.json`의 환산 (Claude Code LLM 잠정 라벨, v4 출력 전 동결).
