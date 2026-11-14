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

**실측 (2026-11-15, GPT-5.4-mini, 평가 190문서, [결과](../../ai/rag_focus_eval/results/gpt-5.4-mini_20261115.md)):** 문서당 입력 평균 3,418 토큰·출력 90 토큰,
190문서 $0.564 (Top 5 한 화면 약 $0.015), 문서당 지연 p50 1.27초·p95 1.84초, Top 5(동시 5) p50 1.57초·p95 2.21초. 출력 잘림 0건.
이 실행은 [평가 1회 한정 외부 전송 예외](../../ai/rag_focus_eval/EXTERNAL_TRANSFER_EXCEPTION.md)이며 운영 승인이 아닙니다.

아래는 실행 전 추정(참고로 남김):

- 2026-11-14 로컬 E2E 코퍼스 dry-run(모델 호출 없음): 평가 38건 × Top 5 = 190문서, 문서당 프롬프트 평균 **7,540자**(시스템+소제목 목록+본문), 소제목 평균 12.0개(최대 18).
- 토큰 수는 측정하지 않았습니다(GPT 토크나이저 미설치). 한국어 1~2자/토큰을 가정하면 문서당 입력 약 3.8k~7.5k 토큰.
- 단가는 실행 전 공식 가격표로 **확인 필요**. 예: 입력 $0.75/1M · 출력 $4.5/1M을 가정하면 문서당 약 $0.003~0.0074(출력 상한 400 토큰 포함), Top 5 한 화면 약 $0.015~0.037, 평가 190문서 상한 약 $1.42.
- 지연·정확도: **미측정** (외부 전송 미승인으로 GPT 호출 안 함, Qwen 미실행).

## 7. 월요일 비교 (Qwen vs GPT, 같은 입력·스키마·기준)

`ai/rag_focus_eval/README.md` 참고. 두 실행의 입력 해시·프롬프트 버전·스키마 지문·코퍼스 지문이 같아야 `compare`가 결과를 냅니다.
