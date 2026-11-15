# rag_focus_eval — 문서별 소제목·근거 요약 비교 평가 (PROPOSED, 백업 브랜치 전용)

SIMULATION / NOT FOR REGULATORY USE. 담당: 최윤지. 운영 코드 `rag_service.document_focus.DocumentFocusService`를 **그대로** 불러
Qwen(`ollama`)과 GPT(`openai`)를 같은 입력·프롬프트(현재 `document-focus-v2`)·스키마·검증·지표로 비교합니다.
v2 = 본문 근거 줄을 먼저 찾고 → 서버가 근거 위치로 소제목 출처를 정하고 → 근거 줄만 요약. (v1 = 소제목 먼저 선택, 커밋 `32d3395`)

## Gold 근거 인용문 `data/focus_eval_gold_quotes_v1.json`

- 라벨 43쌍 모두에 대해 기존 Gold Set의 근거 인용문을 **그대로** 옮긴 파일(`build_input.py --gold-quotes-out`). 새 라벨이 아니며 입력 파일은 바꾸지 않았습니다.
- Evidence Localization 채점: 모델 근거 줄이 Gold 인용문과 공백 무시 **20자 이상 연속 일치**(Gold가 더 짧으면 전체). 일부 Gold 인용은 페이지 전체·다음 소제목 번호를 포함하므로 근거가 길게 겹치는 쪽으로 관대할 수 있습니다.

## 고정 입력 `data/focus_eval_input_v1.json`

- dev38 중 Jev가 `EVIDENCE_ANSWER`로 보낸 **38건**(Action Item 기준, G088은 2건)의 운영 request_text와, 2026-11-14 로컬 E2E에서 얻은
  **B0 Top 5 문서 키(고정)** — 190문서.
- 라벨: Gold 근거가 Top 5 문서 안에 있는 **43쌍**의 정답 소제목 이름(strict 34쌍 / corrected 43쌍). `null` = 문서 머리말.
- 문서 본문·Gold 인용은 넣지 않았습니다. 만든 방법: `build_input.py` (기존 Gold Set·평가 결과는 읽기만).
- 같은 코퍼스(태그 `…:975037032d992290`, `structure-v1-800`)에서 doc_key → DocRef로 풉니다. 키가 없거나 버전이 둘이면 실패합니다.
- 오프라인 평가라 고정 Top 5 문서는 모두 허용 범위로 둡니다(운영 ACL은 API에서 그대로).

## 실행

`DATABASE_URL`(읽기 전용으로 엶), `DOCUMENT_STORAGE_PATH`, `SEARCH_CORPUS_MODEL_TAG`, `SEARCH_CORPUS_CHUNKER_VERSION`이 운영과 같아야 합니다.
결과 파일에는 요약·인용이 들어가므로 `/storage` 아래(gitignore)에 둡니다.

```bash
export PYTHONPATH="backend;ai"        # 컨테이너 안이면 /app/ai:/app/backend
IN=ai/rag_focus_eval/data/focus_eval_input_v1.json
# 0) 프롬프트 크기만 (모델·네트워크 없음)
python -m rag_focus_eval.cli run --backend dry-run --input $IN --out storage/rag/focus/dry.json
# 1) Qwen — EVIDENCE_ANSWER_LOCAL_URL 필요
python -m rag_focus_eval.cli run --backend ollama --input $IN --out storage/rag/focus/qwen.json --label qwen3-8b
# 2) GPT — contracts §0-3 개정 + EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved 일 때만. 단가·상한 필수
python -m rag_focus_eval.cli run --backend openai --input $IN --out storage/rag/focus/gpt.json --label gpt-5.4-mini \
    --price-in <USD/1M 확인값> --price-out <USD/1M 확인값> --budget-usd 2
# 3) 비교
python -m rag_focus_eval.cli compare storage/rag/focus/qwen.json storage/rag/focus/gpt.json
```

- openai: 승인 스위치가 없으면 `BLOCKED`로 바로 끝납니다(호출 0회). 시작 전에 로컬에서 프롬프트 크기로 **상한 비용을 추정**해 `--budget-usd`를
  넘으면 시작하지 않고, 실행 중 실제 usage 비용이 상한에 닿으면 다음 항목부터 멈춥니다(`meta.stopped`).
- 같은 조건 확인: `compare`는 `input_sha256`·`prompt_version`·`schema`·`corpus_fingerprint`가 다르면 거부합니다.
- `--limit N`으로 앞 N건만 시험할 수 있습니다(비교 때는 두 실행이 같은 N).

## 지표 (`evaluate.py`)

| 지표 | 뜻 | 라벨 |
|---|---|---|
| `evidence_localization` | 모델 근거 줄이 Gold 근거 인용문과 일치 (검증 전) | Gold 인용 43쌍 — **자동** |
| `evidence_section_at1_corrected` | 근거 줄이 실제로 속한 소제목(서버 역매핑)이 Gold 소제목 (검증 전) | 43쌍 — 자동 |
| `section_at1_corrected` / `_strict` | 검증 통과 + 소제목 출처가 Gold — **화면 기준 소제목 정답률** | 43 / 34쌍 — 자동 |
| `screen_correct_auto` | 검증 통과 + 소제목 출처 정답 + 근거 일치 (요약 내용은 미포함) | 자동 |
| `validation_pass_rate`, `reason_counts` | 결정적 검증 통과율과 사유 | 자동 |
| `identifier_recall` | 근거 줄 속 숫자·날짜·Lot·코드 중 요약에 남은 비율 | 자동 (참고) |
| Summary Groundedness / Relevance | 요약의 모든 사실이 근거로 뒷받침되는가 / 요청에 직접 답하는가 | **라벨 없음 → 사람 검토** (`--review-csv` → `review`) |
| 검증기 오탐 / 정상 차단 | UNVERIFIED가 옳은 차단이었는가 | **라벨 없음 → 사람 검토** |
| 지연·토큰·비용 | 문서당·Top 5 p50/p95/max, usage 합계, 단가 × usage | 자동 |

검토표: `run ... --review-csv storage/rag/focus/review.csv` → **190행 전부**. `auto_*` 칸은 시스템 결과(사람 판정 아님),
사람 칸 `groundedness`·`relevance`·`completeness`·`identifier_accuracy`·`source_consistency`·`validator_verdict`는 기본 `UNREVIEWED`이며
`PASS`/`FAIL`/`NA`로 채웁니다(표현이 원문과 달라도 사실이 근거와 같으면 PASS, 근거에 없는 사실·다른 소제목 정보가 섞이면 FAIL).
`python -m rag_focus_eval.cli review storage/rag/focus/review.csv` — PASS/FAIL로 채운 칸만 분모(UNREVIEWED·NA는 빠짐).
검토표에는 문서 원문이 들어가므로 `/storage` 아래에 두고 커밋하지 않습니다.

참고 기준선(2026-11-14, 모델 없음): 청크 순위만으로 고른 문서 내 소제목 @1 = 0.558, @2 0.860, @3 0.907 (43쌍, corrected), 무작위 0.105.
**v1 결과(0.791 등)는 소제목 선택 방식이라 v2 수치와 처리 방식이 다릅니다** — 비교할 때 프롬프트 버전을 함께 적습니다.

## 실행 기록

- 2026-11-14 dry-run(로컬 E2E, **모델 호출 없음**): 190문서 모두 DocRef·소제목·페이지 복원 성공, 프롬프트 1,432,585자(문서당 평균 7,540자).
- 2026-11-15 **GPT-5.4-mini 실제 API 실행** ([외부 전송 예외 기록](EXTERNAL_TRANSFER_EXCEPTION.md) 범위): 결과 [results/gpt-5.4-mini_20261115.md](results/gpt-5.4-mini_20261115.md)
  — 선택 @1 0.791 (Hybrid 0.558, 같은 43쌍), 화면 기준 Section@1 0.535, 검증 통과율 0.563, 문서당 p50 1.27초, 총 $0.58.
  ※ **v1(소제목 먼저 선택) 방식**의 결과입니다. v1 출력의 인용을 Gold 인용과 대조한 근거 일치(오프라인, 추가 호출 없음)는 33/43.
- 2026-11-15 v2 dry-run(모델 호출 없음): 190문서 줄 복원 성공(문서당 59–183줄, 평균 101.7), 프롬프트 1,086,923자(문서당 평균 5,721자).
- 2026-11-15 v2 **실제 API 사전 테스트** 5건(G049, $0.0168): 5건 모두 `EVIDENCE_SPANS_SECTIONS` → 전체 실행 안 함. [기록](results/gpt-5.4-mini-v2_pretest_20261115.md)
- 2026-11-15 v2.1 dry-run(모델 호출 없음): 프롬프트 1,227,929자(문서당 6,463자).
- 2026-11-15 **v2.1.1 실제 API 전체 190건** (3회차 예외, 팀원 전원 동의): [결과](results/gpt-5.4-mini-v2.1.1_20261115.md) — 근거 일치 36/43, 화면 기준 Section@1 21/43, 검증 통과 84/148, Top 5 p50 1.05s, $0.5961 (사전 테스트 포함 누적 $0.7015). 요약 품질은 사람 검토 전(1,140칸 UNREVIEWED).
- 2026-11-15 검증기 오프라인 분석(호출 없음): 실험 브랜치 `exp/focus-validator-c1`의 `results/offline_validator_analysis_20261115.md` — 후보 c1·c2·c3·v1b 중 채택 없음, 운영 검증기 유지. 운영 검증기는 다른 소제목 문장·지어낸 서술을 덧붙인 변형 요약의 약 절반을 통과시킴(안전 공백, 기록).
- Qwen: **미실행** (월요일 예정, 절차: runbook §7-1). 원본 결과 파일 목록·SHA-256: [results/STORAGE_MANIFEST.md](results/STORAGE_MANIFEST.md)
