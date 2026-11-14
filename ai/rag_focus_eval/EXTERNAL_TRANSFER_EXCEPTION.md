# 외부 전송 예외 기록 — GPT-5.4-mini 문서별 요약 평가 1회 (2026-11-15)

> SIMULATION / NOT FOR REGULATORY USE. 백업 브랜치 `backup/gpt-document-focus` 전용 기록.
> **contracts §0-3 · CLAUDE.md §14 규칙 자체는 바꾸지 않았습니다.** 아래 범위에 한정된 1회 예외입니다.

| 항목 | 내용 |
|---|---|
| 목적 | PR #178 문서별 소제목·근거 요약 백업의 GPT-5.4-mini 실측 (월요일 Qwen 비교 전) |
| 허용 데이터 | `ai/rag_focus_eval/data/focus_eval_input_v1.json` (sha256 `f8adf0d030ed8f1f89a59c86a22a4d131c3b156b7f0ee35ebb791d6f79703ff1`)의 Top 5 문서 190건 — 합성 더미 문서. 코퍼스 `BAAI/bge-m3@5617a9f6…:975037032d992290` / `structure-v1-800` (지문 `3757c0d7c4ec6ae44f2c224739ea54f8`) |
| 보내는 것 | 문서당 1회: request_text, 문서 제목, 소제목 목록, 그 문서 본문(저장 청크) |
| 모델 | OpenAI `gpt-5.4-mini` 하나 (재시도 0, 타임아웃 30초, 출력 상한 400 토큰) |
| 예산 | 전체 $2 상한 (단가 $0.75 / $4.50 per 1M, OpenAI 모델 페이지 2026-11-15 확인) |
| 승인 스위치 | `EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved`를 **평가 실행 프로세스에만** 설정. compose·`.env`·운영 기본값은 그대로 차단 |
| 동의 | 최윤지(제안자, AI 담당) — 직접. 신예림·유수환 — 동의했다고 최윤지가 2026-11-15에 전달 (서면 회신은 저장소에 없음) |
| 범위 밖 | 다른 문서·실제 문서·운영 트래픽, 다른 모델, 이 평가 이후의 호출. 이후 사용은 §0-3 개정(팀 합의)이 필요 |
