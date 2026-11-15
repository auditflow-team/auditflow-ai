# 문서별 소제목·근거 요약 — 전환·점검·되돌리기 절차 (PROPOSED, 백업 브랜치 전용)

> SIMULATION / NOT FOR REGULATORY USE. 담당: 최윤지. 브랜치 `backup/gpt-document-focus`. **main에 병합하지 않습니다.**
> 설계: [ADR-B1](../architecture-decisions.md) (검토 중) · 계약: [contracts §5-K](../contracts.md) 문서별 소제목 요약 행 (PROPOSED)

## 0. 먼저 확인 — 외부 전송 (contracts §0-3)

- 현재 §0-3은 **문서 제목·본문·청크·인용 구절(실제·합성 모두)의 외부 모델 전송을 금지**합니다. "GMP 더미 문서"라는 이유만으로 허용된 것으로 보지 않습니다.
- 그래서 `EVIDENCE_FOCUS_BACKEND=openai`로 바꿔도 `EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved`가 없으면 **네트워크 호출 전에** 문서마다 `UNAVAILABLE`(`EXTERNAL_DOC_TRANSFER_BLOCKED`)이 됩니다. Top 5는 그대로 보입니다.
- `approved`는 **팀이 §0-3을 개정해 외부 전송 허용 문서를 명시한 뒤에만** 켭니다. 허용 여부가 불명확하면 켜지 않고 보고합니다.
- Jev의 `EXTERNAL_LLM_TRANSFER=synthetic_only`는 **질문 전용**이며 이 기능의 승인이 아닙니다.

## 1. 바뀌지 않는 것

B0 검색(Top 5·순위), Jev J0 라우팅, Action Item 추출, ACL·Scope, QA 승인, PDF 뷰어, Audit Trail 기록 방식, §5-J 근거 답변(`/search/answer`).
문서별 요약은 `/auto-search`의 `EVIDENCE_ANSWER` 경로에서만 만들고, 참고용입니다(증빙 선택·Rule Engine·미리 검사·QA·Release Gate 입력 아님).

## 2. 환경변수

| 이름 | 값 | 기본 |
|---|---|---|
| `EVIDENCE_FOCUS_BACKEND` | 비움(끔) · `ollama` · `openai` | 비움 |
| `EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER` | `approved`일 때만 외부 백엔드 호출 | 비움(차단) |
| `EVIDENCE_FOCUS_OPENAI_MODEL` | openai 모델 ID | `gpt-5.4-mini` |
| `OPENAI_API_KEY` | Action Item 추출과 같은 키 (출력·커밋 금지) | — |
| `EVIDENCE_FOCUS_MAX_PARALLEL` | 문서별 호출 동시 개수 | openai 5 · ollama 1 |
| `EVIDENCE_FOCUS_TIMEOUT_S` | openai 타임아웃(초, 0<x≤120). 재시도 0회 | 30 |
| `EVIDENCE_FOCUS_MAX_OUTPUT_TOKENS` | openai 출력 상한(32~2000). 넘으면 `UNVERIFIED` | 400 |
| `EVIDENCE_ANSWER_LOCAL_URL` · `EVIDENCE_ANSWER_LOCAL_TIMEOUT_S` | ollama일 때 기존 근거 답변 설정 재사용 (모델 `qwen3:8b`) | — |
| `EVIDENCE_ANSWER_ENABLED=true` + Jev 설정 | 라우팅이 `EVIDENCE_ANSWER`를 내야 요약이 만들어짐 | — |
| `VITE_EVIDENCE_ANSWER=true` (프론트) | 카드 아래 요약 줄 표시. 개발 서버 시작·빌드 때 읽음 | 비움 |

잘못된 값(모르는 백엔드, 키 없음, 범위 밖 숫자)은 기능을 **끄는 쪽**으로 처리합니다(fail-closed, 응답 `document_focus: []`).

## 3. 전환 절차

공통: 값은 호스트의 `infra/.env`에만 씁니다(커밋 금지). 키 값은 화면·로그에 출력하지 않습니다.

```bash
# (a) Qwen 로컬 — 호스트 Ollama에 qwen3:8b가 있고 EVIDENCE_ANSWER_LOCAL_URL=http://host.docker.internal:11434
EVIDENCE_FOCUS_BACKEND=ollama
# (b) GPT — §0-3 개정 후에만
EVIDENCE_FOCUS_BACKEND=openai
EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved
# (c) 끄기
EVIDENCE_FOCUS_BACKEND=
```

```bash
docker compose -f infra/docker-compose.yml --env-file infra/.env config --quiet           # 설정 확인
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d --force-recreate backend
# 백엔드와 네트워크를 공유하는 프론트 컨테이너를 쓰는 구성(e2e)이면 프론트도 다시 만듭니다
docker compose -f infra/docker-compose.yml --env-file infra/.env logs --tail=50 backend
```

서비스는 프로세스당 한 번 만들어 캐시하므로(`get_focus_service`) **값을 바꾸면 백엔드를 반드시 다시 시작**합니다. DB 마이그레이션은 없습니다.

## 4. 전환 후 점검

1. 테스트 (네트워크·모델 호출 없음):
   ```bash
   PYTHONPATH=ai python -m pytest ai/tests/test_document_focus.py ai/tests/test_rag_focus_eval.py
   TEST_DATABASE_URL=... python -m pytest tests/backend/search/test_auto_search_focus_with_db.py   # PYTHONPATH=backend;ai
   cd frontend && npm run typecheck && npm test && npm run build
   ```
2. 화면 (v2): EVIDENCE_ANSWER로 분류되는 Action Item을 열면 카드마다 두 항목만 — "소제목 출처: …"(누르면 근거 페이지로 PDF)와
   "요약: …" — 또는 상태 한 줄(근거 없음 / 근거 확인 실패 / 지금은 만들 수 없음). 인용문은 표시하지 않습니다.
   DOCUMENT_SEARCH 건은 화면이 이전과 같아야 합니다.
3. 기록: `EVIDENCE_ANSWER_GENERATED` payload의 `focus_backend`가 고른 값(`ollama`/`openai`)인지, `document_focus[].status`가 화면과 같은지,
   요약 원문이 payload에 없는지(`summary_sha256`만).
4. openai인데 모든 문서가 `EXTERNAL_DOC_TRANSFER_BLOCKED`면 승인 스위치가 꺼진 정상 차단입니다. `MODEL_ERROR`가 연속이면 키·네트워크·타임아웃 확인.

## 5. 되돌리기

- 즉시: `EVIDENCE_FOCUS_BACKEND=`(비움) → 백엔드 재생성. 응답 `document_focus: []`, 기록 payload도 이전과 같은 키로 돌아갑니다.
- 백엔드만 교체: `openai` ↔ `ollama` 값만 바꾸고 재생성 (프롬프트·스키마·검증 동일).
- 코드 되돌리기: main 이미지로 다시 빌드·실행 (이 브랜치는 main에 없음). 저장 데이터·마이그레이션 변화가 없어 데이터 복구 작업은 없습니다.

## 6. 비용·지연

**v2.1.1 실측 (2026-11-15, 현재 코드):** 문서당 입력 3,807·출력 63 토큰, 190문서 $0.5961, 문서당 p50 0.85s·p95 1.20s, Top 5 p50 1.05s·p95 1.35s ([결과](../../ai/rag_focus_eval/results/gpt-5.4-mini-v2.1.1_20261115.md)).

**v1 실측 (2026-11-15, 이전 방식, [결과](../../ai/rag_focus_eval/results/gpt-5.4-mini_20261115.md)):** 문서당 입력 평균 3,418 토큰·출력 90 토큰,
190문서 $0.564 (Top 5 한 화면 약 $0.015), 문서당 지연 p50 1.27초·p95 1.84초, Top 5(동시 5) p50 1.57초·p95 2.21초. 출력 잘림 0건.
이 실행은 [평가 1회 한정 외부 전송 예외](../../ai/rag_focus_eval/EXTERNAL_TRANSFER_EXCEPTION.md)이며 운영 승인이 아닙니다.

아래는 실행 전 추정(참고로 남김):

- 2026-11-14 로컬 E2E 코퍼스 dry-run(모델 호출 없음): 평가 38건 × Top 5 = 190문서, 문서당 프롬프트 평균 **7,540자**(시스템+소제목 목록+본문), 소제목 평균 12.0개(최대 18).
- 토큰 수는 측정하지 않았습니다(GPT 토크나이저 미설치). 한국어 1~2자/토큰을 가정하면 문서당 입력 약 3.8k~7.5k 토큰.
- 단가는 실행 전 공식 가격표로 **확인 필요**. 예: 입력 $0.75/1M · 출력 $4.5/1M을 가정하면 문서당 약 $0.003~0.0074(출력 상한 400 토큰 포함), Top 5 한 화면 약 $0.015~0.037, 평가 190문서 상한 약 $1.42.
- 지연·정확도: **미측정** (외부 전송 미승인으로 GPT 호출 안 함, Qwen 미실행).

## 7. 월요일 비교 (Qwen vs GPT, 같은 입력·스키마·기준)

`ai/rag_focus_eval/README.md` 참고. 두 실행의 입력 해시·프롬프트 버전·스키마 지문·코퍼스 지문이 같아야 `compare`가 결과를 냅니다.
같게 고정할 것: 입력 `focus_eval_input_v1.json`(sha256 `f8adf0d0…ff1`), Gold 인용 `focus_eval_gold_quotes_v1.json`(`a0be46ba…`),
코퍼스 `…:975037032d992290`/`structure-v1-800`(지문 `3757c0d7…`), 프롬프트 `document-focus-v2.1.1`(스키마 지문 `664572c1…`, GPT 실측과 같은 코드 — 커밋 `650559b`).
Qwen 쪽은 이 브랜치의 같은 `DocumentFocusService`를 `--backend ollama`로 실행합니다(문서 외부 전송 없음 — 승인 불필요).

### 7-1. 월요일 실행 절차 (2026-11-15 준비, Qwen 미실행)

같은 조건: 38건 × Top 5 = 190문서 · 출력 계약 v2.1.1(근거 줄 → 범위 → 요약) · 같은 소제목 경계 표시·역매핑 · **같은 검증기(운영 `validate_focus`)** · 같은 지표.
코드는 브랜치 `backup/gpt-document-focus`의 `074bc45` 이후(프롬프트·검증기는 `650559b`와 같음 — 그 뒤 커밋은 평가 도구·문서만).

```bash
# 0) 호스트: Ollama + qwen3:8b (127.0.0.1:11434). 컨테이너에서는 http://host.docker.internal:11434
ollama pull qwen3:8b && ollama list            # 이미지 digest를 결과와 함께 기록
# 1) 코드 확인 — 스키마 지문이 GPT 실측과 같아야 함
PYTHONPATH=ai python -c "from rag_focus_eval.evaluate import schema_fingerprint; print(schema_fingerprint())"   # 664572c116051af3
# 2) 사전 테스트: 문맥 한도가 가장 큰 G049(DOC-021 포함) 1건
docker exec -w /app/backend -e PYTHONPATH=/tmp/focusv2:/app/ai:/app/backend \
  -e EVIDENCE_ANSWER_LOCAL_URL=http://host.docker.internal:11434 -e EVIDENCE_ANSWER_LOCAL_TIMEOUT_S=300 auditflow-e2e-backend-1 \
  python -m rag_focus_eval.cli run --backend ollama --input /tmp/focusv2/rag_focus_eval/data/focus_eval_input_v1.json \
  --gold-quotes /tmp/focusv2/rag_focus_eval/data/focus_eval_gold_quotes_v1.json --only "G049#1" \
  --out /tmp/focusv2/out/qwen_v2_1_1_pretest.json --review-csv /tmp/focusv2/out/qwen_v2_1_1_pretest_review.csv --label qwen3-8b-v2.1.1-pretest
#    확인: metrics.tokens.max_input < 7680, near_local_context_limit == 0 (넘으면 입력 잘림 → 공정 비교 아님, 중단·보고)
#          INCOMPLETE_OUTPUT·MODEL_ERROR 0건, 지연(문서당)
# 3) 전체 190 (동시 1 기본 — 시간이 오래 걸릴 수 있음)
docker exec ... python -m rag_focus_eval.cli run --backend ollama ... --out /tmp/focusv2/out/qwen_v2_1_1_full.json \
  --review-csv /tmp/focusv2/out/qwen_v2_1_1_full_review.csv --label qwen3-8b-v2.1.1
# 4) 비교 (입력·프롬프트·스키마·코퍼스 지문이 다르면 거부)
python -m rag_focus_eval.cli compare storage/rag/focus/gpt_v2_1_1_full_20261115.json storage/rag/focus/qwen_v2_1_1_full.json
# 5) 검토표 (우선순위 정렬, 사람 칸 UNREVIEWED)
python -m rag_focus_eval.cli review-sheet storage/rag/focus/qwen_v2_1_1_full.json storage/rag/focus/qwen_v2_1_1_review_prioritized.csv
```

- **문맥 한도:** Ollama `num_ctx 8192`, 출력 `num_predict 512` → 입력 7,680 토큰까지. GPT v2.1.1 최대 입력은 5,681 토큰(GPT 토크나이저, DOC-021)이며
  Qwen 토크나이저는 측정하지 않았습니다(로컬에 없음). 사전 테스트의 `near_local_context_limit`로 확인합니다.
- **검증기 변경 시:** 실험 브랜치 `exp/focus-validator-c1`의 후보(c1·c2·c3·v1b)는 오프라인 비교만 했고 **채택하지 않았습니다**.
  나중에 검증기를 바꾸면 GPT·Qwen 저장 응답을 **같은 버전으로** 다시 채점합니다(`python -m rag_focus_eval.offline_c1 <run.json> <out.json>`,
  실험 브랜치) — 모델 재호출 없이 가능하고, 변경 전후 결과를 둘 다 보존합니다.
- 결과 원본은 `storage/rag/focus/`에, SHA-256은 `ai/rag_focus_eval/results/STORAGE_MANIFEST.md`에 추가합니다.

## 8. GPT로 바꿔야 할 때 (월요일 Qwen 결과가 낮을 경우) — 2026-11-15 점검

**전제: GPT 문서별 요약은 main에 없습니다.** main 이미지에서 환경변수만 바꾸면 전환되지 않습니다(`EVIDENCE_FOCUS_*`를 읽는 코드가 없음).
이 브랜치 코드로 만든 이미지가 필요합니다.

점검 결과 (main `476f3c1`, 이 브랜치 `ed487fd`):
- 분기 뒤 main 커밋 5개(#177 건별 QA 승인, #179 ADR 정리). 이 브랜치와 겹치는 파일은 `docs/contracts.md`·`docs/architecture-decisions.md`뿐이고 **자동 병합됨(충돌 0)**.
- **main에 새 마이그레이션 `9d4f7b2e6c18`(#177, DB 스키마 변경)** — 이 브랜치에는 없음. main으로 마이그레이션한 DB에 이 브랜치 이미지를 그대로 올리면
  `migrate`가 모르는 리비전에서 실패합니다. → **반드시 최신 main을 병합한 상태로 빌드**합니다.
- 시험 병합(임시 worktree, 푸시 안 함)에서 Alembic head 1개(`9d4f7b2e6c18`), `ai` 문서별 요약 테스트 51 passed,
  `tests/backend/search·governance·api` 443 passed / 1 failed(Windows 전용 `test_synthetic_only_with_external_keys_sends_no_excerpt_anywhere`,
  수정 없는 main에서도 동일 실패, Linux CI 통과).
- API·UI 호환: `/auto-search` 응답에 `document_focus`가 **추가**될 뿐 기존 칸은 그대로(꺼져 있으면 `[]`). 프론트는 이 칸이 없어도 검증 통과.
  main 쪽 프론트(`QuickTop5.tsx`·`autoSearchApi.ts`)는 분기 뒤 바뀌지 않음. `QuickTop5.tsx` 변경은 **유수환님 검토 전**.

전환 절차 (별도 배포 브랜치에서 — main 병합 아님):
```bash
git fetch origin
git switch -c deploy/gpt-document-focus origin/backup/gpt-document-focus
git merge origin/main                       # 충돌 나면 중단하고 보고 (2026-11-15 기준 충돌 0)
# 테스트
PYTHONPATH=ai python -m pytest ai/tests/test_document_focus.py ai/tests/test_rag_focus_eval.py
TEST_DATABASE_URL=... PYTHONPATH="backend;ai" python -m pytest tests/backend/search
cd frontend && npm run typecheck && npm test && npm run build && cd ..
# infra/.env (호스트, 커밋 금지): EVIDENCE_ANSWER_ENABLED=true, Jev 설정, EVIDENCE_FOCUS_BACKEND=openai,
#   EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved (§0-3 개정 또는 팀 동의가 있을 때만), OPENAI_API_KEY
docker compose -f infra/docker-compose.yml --env-file infra/.env config --quiet
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d --build      # migrate가 9d4f7b2e6c18까지 올림
# 프론트: compose의 frontend 서비스는 VITE_EVIDENCE_ANSWER를 넘기지 않습니다(main도 같음).
#   카드 아래 요약을 보려면 VITE_EVIDENCE_ANSWER=true로 개발 서버를 띄우거나(로컬 npm run dev) override 파일로 넘깁니다.
```

화면 E2E 확인 (실제 브라우저):
1. `?api=real`, 담당자(예: `val-1`)로 EVIDENCE_ANSWER로 분류되는 Action Item 열기 → Top 5 카드 5개가 이전과 같은 순서
2. 카드마다 "소제목 출처: …"와 "요약: …"(또는 "요약(일부 답변): …") 두 줄, 또는 상태 한 줄. 인용문 없음
3. 소제목 출처를 누르면 그 카드 아래 PDF가 근거 페이지로 열림
4. DOCUMENT_SEARCH 건은 카드 아래 아무것도 없음 · 기록 `EVIDENCE_ANSWER_GENERATED`의 `focus_backend = openai`, 요약 원문 없음(해시만)
5. `EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER`를 비우고 재시작 → 모든 카드 "지금은 이 문서의 요약을 만들 수 없습니다"(호출 0회)

Qwen으로 되돌리기:
- 같은 배포 브랜치 이미지에서 `EVIDENCE_FOCUS_BACKEND=ollama`(+ `EVIDENCE_ANSWER_LOCAL_URL`), `EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=` 비움
  → `docker compose ... up -d --force-recreate backend` (프롬프트·스키마·검증 동일, DB 변경 없음)
- 기능 자체를 끄기: `EVIDENCE_FOCUS_BACKEND=` 비움 → 재생성 (응답 `document_focus: []`, 기록 payload 기존과 같음)
- main 이미지로 완전 복귀: `git switch main && git pull` 후 `up -d --build`. 이 기능은 DB를 쓰지 않으므로 데이터 복구 없음
  (단 #177 마이그레이션은 main 것이므로 그대로 둡니다)
