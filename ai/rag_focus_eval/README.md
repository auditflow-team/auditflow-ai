# rag_focus_eval — 문서별 소제목·근거 요약 비교 평가 (PROPOSED, 백업 브랜치 전용)

SIMULATION / NOT FOR REGULATORY USE. 담당: 최윤지. 운영 코드 `rag_service.document_focus.DocumentFocusService`를 **그대로** 불러
Qwen(`ollama`)과 GPT(`openai`)를 같은 입력·프롬프트(`document-focus-v1`)·스키마·검증·지표로 비교합니다.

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

| 지표 | 뜻 |
|---|---|
| `section_at1_corrected` / `section_at1_strict` | 검증 통과(ANSWERED)한 요약의 소제목이 정답 — 화면에 보인 결과 기준 |
| `selection_at1_corrected` | 검증 전 모델 선택만 — 선택 능력과 검증 손실을 분리 |
| `labelled_answered_rate` | 정답 문서에서 요약을 보여 준 비율 |
| `unlabelled_no_evidence_rate` | 라벨 없는 문서에서 NO_EVIDENCE 비율 (참고: 라벨 없음 ≠ 답 없음) |
| `validation_pass_rate`, `reason_counts` | 결정적 검증 통과율과 실패 사유(`UNSUPPORTED_FACT`=원문에 없는 숫자·코드 등) |
| `identifier_recall`, `summary_ids_in_quote` | 숫자·날짜·Lot·코드 보존 |
| `latency_ms_per_document`, `latency_ms_per_top5` | p50/p95/max (Top 5는 한 화면 wall time) |
| `tokens`, `cost_usd` | 응답 usage 합계, 단가를 주면 비용 |

참고 기준선(2026-11-14, 모델 없음): 청크 순위만으로 고른 문서 내 소제목 @1 = 0.558, @2 0.860, @3 0.907 (43쌍, corrected), 무작위 0.105.

## 실행 기록

- 2026-11-14 dry-run(로컬 E2E, **모델 호출 없음**): 190문서 모두 DocRef·소제목·페이지 복원 성공, 프롬프트 1,432,585자(문서당 평균 7,540자).
- 2026-11-15 **GPT-5.4-mini 실제 API 실행** ([외부 전송 예외 기록](EXTERNAL_TRANSFER_EXCEPTION.md) 범위): 결과 [results/gpt-5.4-mini_20261115.md](results/gpt-5.4-mini_20261115.md)
  — 선택 @1 0.791 (Hybrid 0.558, 같은 43쌍), 화면 기준 Section@1 0.535, 검증 통과율 0.563, 문서당 p50 1.27초, 총 $0.58.
- Qwen: **미실행** (월요일 예정). 정확도·지연 미측정.
