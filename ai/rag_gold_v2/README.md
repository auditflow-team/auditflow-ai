# rag_gold_v2 — Gold Set v2 E0 Baseline (Dev30 오프라인 검색 평가)

팀 공통 검색 평가 기준선입니다 ([ADR-012](../../docs/architecture-decisions.md#adr-012-gold-set-v2-e0를-검색-평가-공통-기준선으로-사용)).
검색 서비스가 import하지 않는 오프라인 평가 코드이며, 검색 엔진·API·DB는 바꾸지 않습니다.

- **평가 범위:** Gold Set v2 (PR #99) `split=dev` 30문항만. Holdout 18문항은 파싱하지 않고(`rag_step1.gold`), 워크북의
  `RAG검증연결` 시트는 읽지 않습니다. 라벨 검토 대기 G004·G016·G018·G026은 제외하지 않고 `label_review_pending`으로만 표시합니다.
  - **Gold v2 검수 완료 (2026-11-11 최윤지 확인):** 위 4문항을 포함한 Gold v2 48문항 검수가 끝났습니다. 정답 라벨과 E0 기준 결과는 바뀌지 않았습니다. `LABEL_REVIEW_PENDING` 상수와 기준 결과의 `label_review_pending` 값은 **E0를 고정할 당시의 기록**으로 그대로 둡니다. 이 상수가 `frozen_config()`에 들어 있어, 바꾸면 config sha256(`fb94c546…`)이 달라져 E0 재현 확인(`verify`)이 어긋나기 때문입니다 (11/12 안건 8, 최윤지·신예림 합의).
- **ACL:** 검색 ACL 형식이 TBD라 오프라인 평가에는 적용하지 않습니다(`offline_no_acl`). 검색 결과는 증빙 적격성·공개 승인이 아닙니다.

## 고정 설정 (config sha256 `fb94c546f64ea07c71b67ccaa0489e93614af14aac2ab4580cf7a30717a8f7de`)

| 항목 | 값 |
|---|---|
| 코퍼스 | 저장된 STEP 1 structure 코퍼스 `structure-v1-800` (DB `auditflow_rag_structure`), 1,393청크/109문서, 태그 `BAAI/bge-m3@5617a9f…:a294c9f1611c0820`. 재색인 없음, 읽기 전용 세션 |
| 호환성 | `rag_service.compat.CorpusConfig`(저장 태그) + `check_compatibility` (probe 8청크, cosine ≥ 0.9999 후보값). 실패하면 순위 계산 없이 `e0-compat-failed.json`을 쓰고 종료(exit 2) |
| 검색 | `rag_step2.Retriever.rank_chunks(mode="hybrid_doc", depth=50)` 그대로 — BM25·Dense 청크 상위 50 → 문서별 RRF(k=60) |
| Scope | OFF = 제한 없음, ON = `scope_from_gold(metadata_filters)` (contracts §5-A 규칙) |
| 지표 | Hit·Recall·MRR(+nDCG) @5·@10, 30문항 평균. Hard Negative는 전체 HN(60)과 질문 Scope를 통과하는 HN(38)을 구분 |

`freeze`가 만드는 설정은 코드에서 결정적으로 생성되므로, 같은 코드라면 누구나 같은 sha256을 얻습니다.

## 기준 결과 (실측 2026-11-09, [reference/e0-dev30.json](reference/e0-dev30.json))

| Scope | Hit@5 | Recall@5 | MRR@5 | Hit@10 | Recall@10 | MRR@10 | HN@5 전체/Scope | HN@10 전체/Scope |
|---|---|---|---|---|---|---|---|---|
| OFF | 1.000 | 0.983 | 0.933 | 1.000 | 1.000 | 0.933 | 18 / 11 | 29 / 18 |
| ON | 1.000 | 0.983 | 0.933 | 1.000 | 1.000 | 0.933 | 11 / 11 | 19 / 19 |

- 측정 조건: Windows 11, RTX 4070 Laptop 8GB(드라이버 566.14), Python 3.12.10, torch 2.11.0+cu128,
  sentence-transformers 5.7.0, transformers 5.22.1, 질의 인코더 CUDA batch 8. 실행 중 인코더 태그 = 저장 태그, probe 최소 cosine 0.9999998.
- Top 5 밖 정답 1건: G006 DOC-024 (8위, BM25 depth-50 목록 밖). 정답 2위: G003·G021·G029·G030.
- 실행 18.6초(모델 로드 12.9초 포함), 질의 임베딩 p50 31.7ms, 검색 p50 약 2ms/질문 (같은 PC 1회 측정).
- 참조 JSON에는 질문 ID·Top 10 문서 ID·질문별 지표·식별 해시만 있습니다. 질문 원문·문서 제목·경로·접속 정보·Holdout은 없습니다.
- Gold v1 시기의 실험 수치(STEP 2 E1/E2, E3, E4, X 시리즈)와는 Gold·임베딩 환경이 달라 직접 비교하지 않습니다.

## 팀원 재현 절차 (worktree 루트, PowerShell)

### 1. 준비물

| 준비물 | 내용 |
|---|---|
| Python | 3.12 |
| 패키지 | `ai/requirements-rag.txt` (+ GPU면 PyTorch cu128 빌드). 기준과 같은 값: torch 2.11.0, sentence-transformers 5.7.0, transformers 5.22.1 |
| 모델 | BGE-M3 `5617a9f61b028005a4858fdac845db406aefb181` (첫 실행 때 내려받음, 약 2.3GB). 이후 `HF_HUB_OFFLINE=1` |
| DB | 태그 `…:a294c9f1611c0820` 청크가 들어 있는 `auditflow_rag_structure` (아래 3 참고) |
| 접속 정보 | Git 제외 파일 `.env.rag-local`에 `RAG_STRUCTURE_DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:<port>/auditflow_rag_structure` |

### 2. 실행과 검증

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ai/requirements-rag.txt
# GPU: .\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128
$env:PYTHONPATH = 'ai;backend'; $env:PYTHONUTF8 = '1'
$gold = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName
.\.venv\Scripts\python.exe -m rag_gold_v2 freeze --out storage/rag/gold-v2/e0/config.json   # fb94c546… 이어야 함
$env:HF_HUB_OFFLINE = '1'   # 모델을 이미 받았다면
.\.venv\Scripts\python.exe -m rag_gold_v2 run --sha256 fb94c546f64ea07c71b67ccaa0489e93614af14aac2ab4580cf7a30717a8f7de `
  --env-file .env.rag-local --gold $gold --cache <HF 캐시 경로> --out storage/rag/gold-v2/e0
.\.venv\Scripts\python.exe -m rag_gold_v2 verify --report storage/rag/gold-v2/e0/e0-report.json   # reproduced: true / exit 0
```

- `run`은 기존 결과 파일이 있으면 덮어쓰지 않고 멈춥니다. 다시 재려면 다른 `--out`을 쓰세요.
- `verify`는 config·Gold·코퍼스 태그 해시, 질문별 Top 10 문서 순서, 지표를 참조 JSON과 비교합니다. 다르면 차이를 출력하고 exit 1.
- `gpu-check --cache <경로>`는 BGE-M3가 CUDA에 올라가는지만 확인합니다 (순위 계산 없음).
- 새 기준선이 필요하면(코퍼스·설정 변경) `reference --report <e0-report.json> --out <새 경로>`로 만들고 ADR에 기록합니다.

### 3. 재현 제약

- **DB가 가장 큰 제약입니다.** 기준 코퍼스는 로컬 컨테이너(`pgvector/pgvector:pg16`)의 실험 DB에만 있습니다.
  팀원은 (a) DB 백업본을 안전한 경로로 받아 복원하거나(Git에 넣지 않음), (b) GPU에서 같은 버전으로
  `rag_step1 prepare/index`([rag_step1/README.md](../rag_step1/README.md))를 다시 실행합니다. (b)는 태그를 재현하지만
  벡터·Top 10이 완전히 같은지는 **미측정**입니다 — `verify`로 확인하세요.
- CPU로 재색인하면 태그가 달라져 `CorpusConfig`가 `UNKNOWN_CORPUS`로 거부합니다(설계상 fail-closed).
- 질의 인코더는 CPU에서도 호환성 검사를 통과합니다(PR #73: cosine 0.9999996). 다만 CPU 인코더로 v2 E0 Top 10이 같은지는
  **미측정**이며, `--device cpu` 실행 후 `verify`로 확인합니다.
- `ai/requirements-rag.txt`는 범위 지정이라 다른 버전이 설치될 수 있습니다. 비교 결과가 다르면 위 버전부터 맞추세요.
- Windows는 `PYTHONPATH='ai;backend'`, Linux/CI는 `ai:backend`.
- `backend/dummy_data/~$*.xlsx`(Excel 잠금 파일)는 커밋하지 않습니다.

## 테스트

`ai/tests/test_rag_gold_v2.py` — 지표 계산·실패 분류·설정 결정성·참조 생성/비교, 그리고 커밋된 참조 JSON이 dev 30문항만
담고 질문 원문·로컬 값이 없으며 요약값이 질문별 지표 평균과 일치하는지 확인합니다. DB·모델·torch 없이 CI에서 실행됩니다.
