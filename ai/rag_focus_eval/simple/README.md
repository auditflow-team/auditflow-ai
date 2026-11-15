# Document Focus Simple — 문서별 "관련 내용 유무 + 요약 + 근거 줄" (실험 전용, `exp/focus-v4`)

> SIMULATION / NOT FOR REGULATORY USE. 담당: 최윤지. main 미병합, 기본 비활성. v3·v4 원본·결과는 그대로 보존합니다.
> 바꾸지 않음: B0 Top 5, Jev, DOCUMENT_SEARCH, main 운영 코드, Gold Set·입력셋, API·DB, Audit Trail. 이전 v5 A/B/C 설계는 취소됨.

## 계약

- 모델 출력: `{"has_related_content": bool, "summary_sentences": [{"text", "evidence_lines": [int]}]}` — 역할 분류 없음.
- 서버: 문장마다 그 문장의 근거 줄로 검증(s1 관계 검사 + 빈 체크박스·절차서 예시·구버전·승인 대기 + 다른 Lot 대상 귀속), 통과한 문장만 표시,
  문장별 실제 소제목·PDF 페이지(여러 개 가능). 근거 줄이 PDF 페이지에 없으면 그 문장은 표시하지 않음. 출처를 만들지 않음.
- 화면(Top 5 다섯 개 모두, 원본 링크 항상): `SUMMARY` 검증된 요약 / `NO_RELATED` "이 문서에서 요청과 관련된 내용을 찾을 수 없습니다."(요약·출처 없음) /
  `UNVERIFIED` 관련 있다고 했으나 검증된 문장 없음 → 미표시 / `UNAVAILABLE` 호출 전 차단.
- 1.1 (2026-11-15, GPT 사전 테스트 후·전체 실행 전): 문장 속 식별자 코드가 문서 머리말(10줄)에 있으면 그 코드만 근거로 인정. 이전 체크섬: `FREEZE_SHA256SUMS_simple-1_superseded`.
- 한계: 질문에 코드(L-2507 등)가 없으면 "다른 대상의 값을 요청 대상처럼" 쓴 문장을 서버가 확인할 수 없음(프롬프트 지시 + 판정으로만 측정).

## 동결 (GPT 2026-11-15 = Qwen 2026-11-16)

| 항목 | 값 |
|---|---|
| 입력 | `focus_eval_input_v1.json` `f8adf0d0…`, 190문서 순위 고정 |
| 렌더링 입력 | `storage/rag/focus/simple_frozen_prompts_20261115.jsonl` `1ed65351…0817` (본문 없음, 문서별 SHA-256). 다르면 `PROMPT_NOT_FROZEN`(호출 안 함) |
| 계약 지문 | **`b86ace6574de1d8c`** (검증기 `focus-validator-simple-1.1`) — `cli_simple contract`로 확인. 프롬프트·스키마·검증 함수 소스·정규식·생성 설정 포함 |
| GPT 결과 | `storage/rag/focus/gpt_simple_full_20261115.json` `93c9b289…` (비교 기준) |
| 생성 | `backends_v4.GENERATION`: temperature 0, 출력 상한 1,500, Qwen `num_ctx 16384`·`think false`, 재시도 0 |
| 라벨·판정 | `../v4/data/role_labels_claude_v1.json`(관련 있음/없음 환산, Claude 잠정), `JUDGE_RUBRIC.md` |
| 체크섬 | `FREEZE_SHA256SUMS` (`sha256sum -c`) |

## 실행

`sh ai/rag_focus_eval/simple/run_simple.sh check | gpt-pretest | gpt-full | qwen-pretest | qwen-full | score`

Qwen 전 점검: 같은 코퍼스(지문 `3757c0d7…`)·같은 PDF, `contract` 지문이 GPT 결과 `meta.contract`와 같을 것, `qwen3:8b` 로컬 gguf,
사전 테스트에서 `context_overflow == 0`·`output_truncated` 확인 후 전체. 외부 전송 없음.

## 강의실 PC (DB 없이) — 2026-11-15 추가

- `snapshot.py` + `cli_simple ... --snapshot <focus_corpus_snapshot_20261115.json>`: 190문서의 저장 청크·PDF 페이지 원문 스냅샷으로 실행 (DB·Docker·PDF 파서 불필요).
  스냅샷으로 다시 만든 동결 입력이 원본과 바이트 동일, GPT 원출력 190건 재검증 결과가 DB 경로와 차이 0건 (컨테이너·Windows venv 모두 확인).
- 동결 확인: `python ai/rag_focus_eval/simple/verify_freeze.py --data <패키지>` — `FREEZE_SHA256SUMS`는 **LF로 맞춘 내용**의 SHA-256 (줄바꿈 무관).
  `FREEZE_SHA256SUMS_gpt_run_20261115`는 GPT 실행 시점의 이 PC 파일 바이트 기준 기록(보존용). 프롬프트·검증기 내용은 바뀌지 않음(계약 지문 동일).
- Windows 실행: `run_simple.ps1` (check · qwen-pretest · qwen-full · score). 절차: [QWEN_CLASSROOM_GUIDE.md](QWEN_CLASSROOM_GUIDE.md)
