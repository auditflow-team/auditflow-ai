# Document Focus v4 — 문서 역할 구분 요약 (실험 전용, `exp/focus-v4`)

> SIMULATION / NOT FOR REGULATORY USE. 담당: 최윤지. main 미병합, 기본 비활성. EVIDENCE_ANSWER의 **문서별 요약** 실험만 다룹니다.
> 바꾸지 않은 것: B0 Top 5, Jev, DOCUMENT_SEARCH, main 운영 Qwen 답변(`rag_service.answer`), v3 모듈(`rag_service.document_focus`),
> Gold Set·입력셋, API·DB, Audit Trail. 설계 배경: [../design/evidence_answer_v4_role_design.md](../design/evidence_answer_v4_role_design.md)
> (설계 초안의 역할 이름 `REFERENCE`/`NO_RELEVANT_EVIDENCE`/`TARGET_UNCLEAR`는 구현에서 `SUPPORTING_REFERENCE`/`INSUFFICIENT_EVIDENCE`/`REVIEW_REQUIRED`로 정했습니다.)

## 구성

| 파일 | 내용 |
|---|---|
| `focus_v4.py` | 프롬프트 `document-focus-v4`, 스키마, 검증기 `focus-validator-v4.0`, 서비스 |
| `backends_v4.py` | 공통 생성 설정 `GENERATION` + GPT/Qwen 어댑터 (요청 형식 차이만) |
| `evaluate_v4.py` | 평가기 (GPT v4·Qwen v4·GPT v3 재채점 공통) |
| `cli_v4.py` | `freeze-prompts` · `run` · `rescore` · `baseline-v3` · `judge-sheet` · `judge-metrics` · `compare` · `contract` |
| `offline_v4.py` | v3 저장 응답 + v4 서버 규칙 (호출 없음) |
| `ROLE_RUBRIC.md` · `data/role_labels_claude_v1.json` | 역할 라벨 기준과 190문서 라벨 (**Claude Code LLM 잠정 판정, 사람 검토 아님**, v4 출력 전 동결) |
| `JUDGE_RUBRIC.md` | 요약 판정 기준 (6기준) |
| `FREEZE_SHA256SUMS` | 동결 파일 체크섬 (`sha256sum -c`) |
| `run_v4.sh` | 실행 명령 (GPT 오늘·Qwen 내일) |

## 출력 계약

문서마다 `status` 하나: `ANSWERED`(역할 TARGET_RECORD / SUPPORTING_REFERENCE / REVIEW_REQUIRED / TARGET_MISMATCH) · `NO_EVIDENCE`
("이 문서에서 요청과 관련된 근거를 확인하지 못했습니다.") · `HOLD`(대상 관계 미확인, 보류) · `UNVERIFIED`(검증 실패, 요약 미표시) · `UNAVAILABLE`.
- 요약 문장마다 `kind`(DIRECT/REFERENCE)와 **문장별 출처**(서버가 근거 줄 → 실제 소제목·PDF 페이지로 결정, 여러 소제목 가능). 참고 문장은 화면에 "(참고) ".
- 불일치 안내는 서버 틀 문장이며 질문·문서 원문에 글자 그대로 있는 값만 넣습니다. 출처는 그 문서 줄의 위치.
- 서버 역할 규칙은 **확인하거나 보수적으로만** 바꿉니다: 질문 코드(L-2507 등)가 문서에 없고 같은 계열 다른 코드가 있으면 불일치 /
  질문이 현행본을 묻는데 문서 머리에 구버전 표시가 있으면 불일치 / 질문 코드가 문서에 없으면 TARGET_RECORD → REVIEW_REQUIRED /
  모델의 불일치 주장은 두 값이 원문에 있고 질문 표현이 문서 어디에도 없을 때만 인정(아니면 HOLD).
- 문장 검사: s1(`validator_v3s`, 대상·속성·값 관계) + v4 추가 — 빈 체크박스를 결과로 단정 / 절차서 예시 값에서 '예시' 삭제 /
  구버전을 현행으로 / 승인 대기를 승인으로 / 참고 문장이 실제 기록처럼 / 참고 자료 문서의 DIRECT 문장. 하나라도 실패하면 문서 전체 보류.

## 동결 조건 (GPT 2026-11-15 = Qwen 2026-11-16)

| 항목 | 값 |
|---|---|
| 입력 | `data/focus_eval_input_v1.json` sha256 `f8adf0d0…03ff1` (38 Action Item × Top 5 = 190, 순위 고정) |
| 코퍼스 | 지문 `3757c0d7c4ec6ae44f2c224739ea54f8`, `BAAI/bge-m3@5617a9f6…:975037032d992290`, `structure-v1-800` |
| 렌더링 입력 | `storage/rag/focus/v4_frozen_prompts_20261115.jsonl` — 문서마다 prompt SHA-256·글자 수·줄 수·페이지 범위·DocRef (본문 없음). `run`은 다르면 그 문서를 호출하지 않음(`PROMPT_NOT_FROZEN`) |
| 프롬프트·스키마·검증 규칙 | `contract` 지문 (`cli_v4 contract`) — 프롬프트·스키마·상수·정규식·검사 함수 소스 포함 |
| 생성 설정 | temperature 0, 출력 상한 1,500 (GPT `max_completion_tokens` / Qwen `num_predict`), Qwen `num_ctx 16384`, `think: false`, 재시도 0 |
| 라벨·판정 기준 | `data/role_labels_claude_v1.json`, `ROLE_RUBRIC.md`, `JUDGE_RUBRIC.md` |
| 평가 코드 | `evaluate_v4.py` (+ 의존 모듈 해시는 실행 결과 `meta.code_sha256`에 기록) |

토크나이저가 달라 같은 숫자 상한이 같은 조건은 아닙니다. 대신 두 모델 모두 입력 잘림 0건(`context_overflow`), 출력 잘림(`finish_reason=length`) 건수,
실제 입력·출력 토큰을 결과에 기록하고 보고합니다. 평가 기준은 Qwen 실행 후 바꾸지 않습니다.

## 2026-11-16 Qwen 실행 전 환경 점검 (고성능 PC)

1. 코드: 브랜치 `exp/focus-v4`(푸시 승인 후) 또는 같은 파일 복사. `sha256sum -c ai/rag_focus_eval/v4/FREEZE_SHA256SUMS` 모두 OK.
2. 저장 파일: `storage/rag/focus/v4_frozen_prompts_20261115.jsonl`(sha256 `53449973…9935`)과 GPT v4 결과 `gpt_v4_full_20261115.json`
   (sha256 `7e395920dc049e959ca5ec4c087e5f0a03a1ff6809d4aa9cb8d816828fcde602`)을 복사. `sha256sum`으로 확인 (전체 목록: `SHA256SUMS_v4_20261115.txt`).
   - **실행 전 팀 결정:** 검증기 v4.0 그대로(A) 또는 v4.0.1로 GPT·Qwen 모두 재검증(B). 결과 보고서 `../results/gpt-5.4-mini-v4_20261115.md` "Qwen 비교 전 결정 필요" 참고.
     (B)는 재검증 명령을 먼저 추가해야 하며, 프롬프트·동결 입력은 그대로.
   - GPT 기준 실측: 입력 최대 6,547 / 출력 최대 480 토큰(GPT 토크나이저), 출력 잘림 0. Qwen은 자기 토크나이저 기준 `context_overflow`·`output_truncated`를 확인.
3. DB·PDF: 같은 합성 코퍼스(지문 `3757c0d7…`)와 같은 PDF(`DOCUMENT_STORAGE_PATH`). 다르면 렌더링 입력이 달라져 모든 문서가 `PROMPT_NOT_FROZEN`으로 멈춤(호출 없음).
4. `python -m rag_focus_eval.v4.cli_v4 contract`의 `contract`가 GPT 결과 `meta.contract`와 같을 것.
5. Ollama: `qwen3:8b` 로컬 gguf(`/api/tags`), `EVIDENCE_ANSWER_LOCAL_URL`이 허용 로컬 주소. VRAM: `num_ctx 16384`에서 메모리 부족이면 중단하고 보고(설정을 바꾸면 비교 조건이 달라짐).
6. 사전 테스트 1건(`--only G049#1`) → `usage.context_overflow == 0`, `output_truncated` 확인 → 전체 190.
7. 외부 전송 없음 (로컬). GPT 키·승인 스위치는 설정하지 않음.
