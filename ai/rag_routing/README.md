# R1 — Jev 질문 라우팅 실험 (`rag_routing`)

> **SIMULATION / NOT FOR REGULATORY USE.** 독립 연구·평가 실험입니다. 운영 RAG, QA, Context Checker, Release Gate에 연결하지 않습니다.

## 목적

사용자 질문을 두 경로로 분류할 수 있는지 Jev(TypeSafe AI)로 확인합니다.

| 라벨 | 의미 |
|---|---|
| `DOCUMENT_SEARCH` | 관련 문서나 보고서 자체를 찾는 질문 |
| `EVIDENCE_ANSWER` | 문서 내부의 구체적 내용, 수치, 조건, 원인 등을 묻는 질문 |

## 실험 제한사항 (운영 도입 전 별도 ADR 승인 필요)

- **LLM 역할 범위 밖입니다.** CLAUDE.md §14와 ADR-004(검토 중)는 LLM을 Action Item 추출과 색인용 Contextual 문맥 생성에만 쓰도록 정합니다. 질문 라우팅은 그 범위 밖이므로 이 실험 밖에서 쓰지 않습니다. §14와 ADR-004는 바꾸지 않았습니다.
- **외부 API를 씁니다.** 질문 텍스트가 `https://api.typesafe.ai`로 전송됩니다. 합성 질문만 씁니다. 실제 감사 문서나 개인정보를 넣지 않습니다.
- **판단에 쓰지 않습니다.** 라우팅 결과를 증빙 적격성, QA, 공개 승인 판단에 쓰지 않습니다.
- 운영에 도입하려면 별도 ADR을 만들고 팀 승인을 받아야 합니다.
- Gold v2, Content v1(ADR-013), E0, 기존 평가 결과, 해시 고정 파일은 바꾸지 않습니다. 라우팅 라벨은 아래 별도 파일에 둡니다.
- Holdout22(Gold v2 holdout 18 + Content v1 holdout 4)는 읽지 않고, 프롬프트 설계·API 호출에 쓰지 않습니다.

## 평가 라벨과 프롬프트

| 파일 | 내용 | 상태 |
|---|---|---|
| `labels/route_labels_dev38_v1.json` | Dev38(Gold v2 dev 30 + Content v1 dev 8) 질문 원문·라우팅 정답·판단 근거·모호성 메모. DOCUMENT_SEARCH 30 / EVIDENCE_ANSWER 8 | 채택 (2026-11-11). G018은 DOCUMENT_SEARCH, 모호성 기록 |
| `prompts/router_prompt_v1_draft.json` | `Choice(instructions, criteria)` 프롬프트 초안 | 분류 기준 유지로 결정 (2026-11-11) |
| `experiments/r1_dev38_j0_j1_v1.json` | J0(Zero-shot)·J1(Few-shot) 고정 설정: 프롬프트 원문·해시·모델·SDK·지표·출력 스키마. `experiments.py`가 초안에서 결정적으로 생성 | 고정 (sha256 LF `be1810bb…`). API 호출 전 |
| `dataset.py` | Dev38 로더. 라벨 파일을 Gold v2(`load_dev_gold`)·Content v1 dev 행과 원문까지 대조, 불일치 시 중단 | |
| `evaluate.py` | 배치 평가기 (`freeze` / `plan` / `run --call-api --sha256`) | Mock으로만 검증 |

| `rule_router.py` | R0 규칙 라우터 (5개 규칙, 우선순위 고정, 외부 API 없음) | Dev38 실행 완료 |
| `openai_router.py` | G0 GPT-4o-mini 라우터 (`gpt-4o-mini-2024-07-18`, JSON Schema enum, temperature 0, 재시도 0). J0 instructions·criteria 원문 재사용 | Dev38 실행 완료 |
| `baselines.py` · `experiments/r1_dev38_baselines_v1.json` | R0·G0 설정 고정(sha256 LF `cf13d8ac…`), 실행, R0·J0·J1·G0 비교(McNemar 정확검정) | 고정 |
| `labels/cross_expression_draft_v0.json` | 교차 표현 질문 27개 초안(DS 14 / EA 13, 대조쌍 6) | DRAFT 원본 보존, `eval_allowed=false` |
| `labels/cross_expression_v1.json` (+ `.sha256`) | 검수본. 문항·라벨·검수 근거·근거 인용(PDF 원문 대조)·v0 대비 수정 내역·탐색 이력. 평가 대상 26 (DS 14 / EA 12), X14 HOLD | 고정 (sha256 LF `e7a9cace…`). 아직 어떤 라우터로도 실행하지 않음 |

### Dev38 결과 (2026-11-11 측정, 이 PC·같은 네트워크, 1회 실행)

| 비교군 | Accuracy | Macro-F1 | 오류 문항 | 실패 | p50 / p95 (ms) | 비용 (USD) |
|---|---|---|---|---|---|---|
| R0 규칙 | 1.0000 | 1.0000 | 없음 | 0 | <0.1 (로컬) | 0 |
| J0 Jev Zero-shot (05:20Z) | 0.9737 | 0.9622 | G012 | 0 | 160.8 / 198.7 | 0.0014 (33,509 입력 토큰 × $42/Btok) |
| J1 Jev Few-shot (05:20Z) | 0.9474 | 0.9272 | G004, G012 | 0 | 164.4 / 195.9 | 0.0017 |
| G0 GPT-4o-mini (05:33Z) | 0.9737 | 0.9622 | G025 | 0 | 681.0 / 1200.4 | 0.0033 (21,262 입력 + 255 출력 토큰) |

- 모든 쌍의 차이는 McNemar 정확검정 p = 1.0입니다(불일치 문항 0~2개). **어느 비교군의 우위도 통계적으로 입증되지 않았습니다.** J0는 J1보다 단순·저비용이라 Jev 대표 후보로 정했습니다.
- R0가 38/38인 것은 Dev38의 표면 편향 때문입니다(DS 30개 전부 '가져와·보여줘' 규칙, EA 8개 전부 의문사 규칙으로 결정). 교차 표현 초안에서는 로컬 사전 점검에서 R0가 27개 중 7개를 틀립니다(라벨 미검수, 평가 아님).
- 지연시간은 실행 시점·제공자 엔드포인트가 달라 모델 속도만의 차이가 아닙니다(`r1_dev38_baselines_v1.json`의 `latency_conditions`).
- 결과 원본: `storage/rag/query-routing/` 아래 `r1-dev38-20261111T052008Z`, `r0-dev38-20261111T053319Z`, `g0-dev38-20261111T053349Z`, `compare-dev38-20261111T053401Z` (Git 제외).

### 운영 후보 · Holdout22 준비 (미실행)

| 파일 | 내용 | 상태 |
|---|---|---|
| `experiments/ops_candidate_j0_jev-1.14.0_draft.json` | J0 프롬프트 그대로(prompt sha256 `ed78300a…`), 모델만 `jev-1.14.0` 고정, 실패 시 DOCUMENT_SEARCH 복귀, confidence 임계값 없음 | DRAFT 고정 (sha256 LF `aecc3427…`). 운영 미연결, 버전 고정은 호출로 미검증 |
| `holdout_eval.py` | Holdout22 로더(원문 출력·저장 안 함, 사전 등록 라벨 규칙: Gold v2 → DS, Content v1 `content_fact` → EA), preflight(Dev 1건으로 모델 고정 확인 후 진행), R0·J0-ops·G0 실행 | 평가 설정 **미고정**: G060(category '판단 원칙') 포함·제외 결정 전에는 `run` 불가. 실제 Holdout 파일로는 아무것도 실행하지 않음 |

### 교차 표현 v1 결과 (스트레스 테스트, Dev38과 별도·합산 금지)

`cross_eval.py` · `experiments/r1_cross_v1_r0_j0_g0_v1.json`(sha256 LF `faa21f4f…`). 26문항(DS 14 / EA 12), X14 제외. 2026-11-11 05:53Z, J0·G0 번갈아 호출, 결과 `storage/rag/query-routing/cross-v1-20261111T055346Z/results.json`.

| 비교군 | Accuracy | Macro-F1 | 오류 문항 | 실패 | p50 / p95 (ms) | 비용 (USD) |
|---|---|---|---|---|---|---|
| R0 | 0.7692 | 0.7636 | X05·X06·X20·X22 (MISSED), X11·X12 (FALSE) | 0 | 로컬 | 0 |
| J0 | 1.0000 | 1.0000 | 없음 | 0 | 164.4 / 201.1 | 0.00096 |
| G0 | 0.9231 | 0.9231 | X12·X18 (FALSE) | 0 | 625.2 / 1084.1 | 0.00229 |

- McNemar: J0 vs G0 p = 0.5, R0 vs J0 p = 0.031, R0 vs G0 p = 0.22. R0 대비 차이는 R0 예측을 본 뒤 만든 셋이라 **설계상 예상된 결과**이며 독립 증거가 아닙니다.
- X14는 `labels/no_evidence_probes_v0.json`에서 근거 없음 / 답변 보류 확인용으로 따로 관리합니다(라우터 비교에 쓰지 않음).

- **J0 / J1**: J1 = 초안 instructions 그대로(판단 방법 1~5항 + 가상 예시 6개), J0 = 같은 instructions에서 가상 예시 블록만 뺀 것. criteria·모델·타임아웃·재시도·데이터·지표는 공통 블록 하나를 공유합니다.
- **범위 제외**: Holdout22, 승인·적격성 판단 질문(Dev38에 없음). 운영에서 판단 질문은 별도 안전 처리 대상이며 EVIDENCE_ANSWER로 보내는 것을 기본값으로 삼지 않습니다(TBD).
- **해시 기준**: 텍스트 파일(Content v1, 라벨, 프롬프트, 설정)의 sha256은 줄바꿈을 LF로 정규화한 값입니다. Windows `core.autocrlf=true` 체크아웃(CRLF)과 git blob 내용이 같은 값을 갖게 하기 위해서입니다. xlsx는 원시 바이트 해시입니다.

- 라우팅 라벨은 검색 정답 문서 라벨(`relevant_doc_ids`)과 다릅니다. 원본의 `expected_route`(전부 `RETURN_DOCUMENTS`)는 검색 평가용 필드라 쓰지 않습니다.
- 라벨 파일은 origin/main `2b29f99`의 원본(Gold v2 xlsx sha256 `4e42ec53…`, Content v1 sha256 `114e8038…`)에서 dev 행만 읽어 만들었습니다.
- 알려진 한계: Dev38은 DOCUMENT_SEARCH가 모두 명령형·문서번호 포함, EVIDENCE_ANSWER가 모두 의문형·문서번호 없음이라 표면 신호만으로도 38/38이 가능합니다. Dev38 정확도만으로 의미 기준을 입증하지 않습니다.
- 판단·승인·적격성 질문의 라우팅 처리는 **TBD**입니다(Dev38에 해당 문항 없음).

## 환경

```powershell
cd C:\Users\Admin\auditflow-ai\.worktrees\rag-query-routing
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ai/requirements-routing.txt
```

API 키는 Worktree 루트의 `.env`에 사용자가 직접 넣습니다(`.gitignore` 153행으로 제외됨). 스크립트는 이 파일만 읽고, 셸 환경변수는 쓰지 않습니다.

```
TYPESAFE_API_KEY=<사용자가 입력>
```

## 실행

```powershell
$env:PYTHONPATH='ai'
.\.venv\Scripts\python.exe -m rag_routing.route_one              # 계획만 출력 (호출 없음)
.\.venv\Scripts\python.exe -m rag_routing.route_one --call-api   # 실제 1회 호출 (승인 후)
.\.venv\Scripts\python.exe -m pytest ai/tests/test_rag_routing.py   # 오프라인 테스트
```

Dev38 배치 평가 (J0/J1):

```powershell
$env:PYTHONPATH='ai;backend'
.\.venv\Scripts\python.exe -m rag_routing.evaluate plan                       # 호출 없음: 데이터 대조·설정 재생성 비교·호출 수(76)
.\.venv\Scripts\python.exe -m rag_routing.evaluate run --call-api --sha256 <설정 sha256>   # 실제 호출 (승인 후)
```

- `run`은 고정 설정이 지금 코드·프롬프트·라벨로 다시 만든 설정과 같고, `--sha256`이 일치할 때만 호출합니다. 결과는 `storage/rag/query-routing/r1-dev38-<UTC>/results.json`(덮어쓰지 않음).
- 지표: strict(38문항, 실패 = 오답) 기준 Accuracy·Macro-F1·클래스별 P/R/F1, 혼동행렬(FAILED 열 포함), 결과 유형(FALSE_EVIDENCE·MISSED_EVIDENCE·TIMEOUT·CONNECTION_ERROR·API_ERROR·PARSE_ERROR), G018 별도, J0·J1 문항별 비교, 지연 p50/p95, 토큰 합계, 응답 모델 일치 여부. 비용은 SDK에 필드가 없어 `null`.

단일 호출 결과는 `storage/rag/query-routing/route-one-<UTC>.json`에 저장됩니다(Git 제외). 기록 항목은 선택 라벨, 정답 여부, confidence·확률, 지연 시간(ms), 요청·응답 모델 ID, SDK 버전, 토큰 수(API가 보고할 때), 오류입니다. 비용은 SDK 응답에 없어 `null`입니다.

- 자동 재시도 없음: SDK 기본값(2회)을 `RetryPolicy(max_retries=0, api_connection_error=False, api_timeout_error=False)`로 끕니다.
- 지연 시간은 클라이언트 생성부터 응답까지의 실험 측정값이며 운영 응답 시간이 아닙니다.

## 상태

- 단일 질문 스크립트, Dev38 라벨·로더, J0/J1 고정 설정, 배치 평가기, 오프라인 테스트(`test_rag_routing.py`, `test_rag_routing_labels.py`, `test_rag_routing_eval.py`, Mock 응답만 사용)가 있습니다.
- Dev38 J0·J1(Jev 76회)·G0(OpenAI 38회)·R0(로컬) 실행 완료. 결과는 위 표. 교차 표현 셋은 미검수라 API 평가하지 않음.
- `test_rag_routing_baselines.py`는 `openai`가 필요합니다. 현재 `requirements-routing.txt`에는 `openai`·`httpx2`가 없어 수동 설치 상태입니다(CI 변경안과 함께 정리 예정).
- Holdout22는 사용하지 않습니다.
- **CI 주의**: CI(`ai/requirements.txt` + `AI_TEST_EXTRAS`)에는 `typesafe-sdk`·`httpx2`가 없어, 이 테스트들을 그대로 병합하면 `pytest ai/tests`가 import 오류로 실패합니다. 병합 전에 처리 방식을 정해야 합니다(미결정).
