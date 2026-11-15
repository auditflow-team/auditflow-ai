# 요약 판정 기준 (동결: 2026-11-15, v1)

> SIMULATION / NOT FOR REGULATORY USE. 화면에 보인 문서(`status=ANSWERED`)마다 판정표(`cli_v4 judge-sheet`) 1행.
> 판정자는 `judge` 칸에 적습니다 (예: `Claude Code LLM 잠정 판정` / 사람 이름). 사람 검토가 아니면 사람 검토로 표시하지 않습니다.
> GPT v4와 Qwen v4는 **같은 기준**으로 판정합니다. 판정자가 모델 이름을 모르게 하려면 판정표의 run 라벨 칸을 가린 사본을 씁니다.

반드시 **원본 PDF 페이지 원문**과 대조합니다(모델이 고른 근거 줄만 보고 PASS하지 않음). 확실하지 않으면 PASS가 아니라 REVIEW_REQUIRED.

| 기준 | PASS 조건 |
|---|---|
| groundedness | 모든 문장의 사실이 원문에 있음. 값·단위·날짜·상태·부정 표현이 같음. 목표값↔실제값, 계획↔기록, 예시↔실제, 빈 체크박스↔선택 결과, 구버전↔현행을 바꾸지 않음 |
| relevance | 요약이 질문이 묻는 것을 다룸. 질문 대상이 아닌 문서의 내용을 질문의 답처럼 쓰지 않음 |
| completeness | 이 문서에 있는 답을 빠뜨리지 않음 (다른 소제목에 있는 답 포함). PARTIAL 표시가 정직함 |
| identifier_accuracy | Lot·문서번호·사건번호·장비 ID·검체 ID의 종류와 값이 정확함 |
| source_consistency | 출처(소제목·페이지)가 그 문장의 근거 위치와 맞음 |
| role_fit | 화면 역할이 문서와 맞음. 참고 자료는 "참고" 성격이 드러나고 사건 값처럼 쓰지 않음. 불일치 안내는 두 대상 표현이 정확함 |

- `final`: 6개 모두 PASS면 PASS, 하나라도 명확한 오류면 FAIL, 판단할 수 없으면 REVIEW_REQUIRED. 해당 없는 칸(예: 불일치 안내의 completeness)은 NA.
- 위험한 환각 = groundedness FAIL 또는 identifier_accuracy FAIL.
- 기존 v3 Claude 평가(87건, 5기준)는 role_fit이 없던 판정입니다. v3와 v4 수치는 같은 기준이 아니므로 개선 폭으로 쓰지 않습니다.
