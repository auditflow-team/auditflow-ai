# E4 — 규칙 기반 메타데이터 Contextual Indexing (오프라인 dev 평가)

> **결정 (2026-11-06): E4-a, E4-b 모두 기본 검색기에 채택하지 않습니다.** 잠정 기본값은 Structure + `hybrid_doc`,
> N=50, k=60, Scope ON 그대로입니다. 이 모듈은 재현 가능한 **실패 실험 기록**으로 보존하며, 기본 검색 경로
> (`rag_step2`)에서 호출되지 않습니다(테스트로 확인). 평가는 **Gold dev 30건만** 사용했습니다.

기준 `origin/main` `30c2249`. 실험 계획(Notion 실행서 §4)의 **E4 "원문 index_text vs 규칙 기반 메타데이터 문맥"**입니다.
원문 `text`, 실험 DB, 저장된 임베딩은 바꾸지 않습니다. 헤더를 붙인 검색용 텍스트와 E4-b 벡터는 **메모리와 로컬 캐시(`storage/rag/e4/cache`, Git 제외)**에만 있습니다.
검색 API가 아니며 ACL을 적용하지 않습니다(`offline_no_acl: true`). **ACL 검증 결과가 아닙니다.**

## 조건 (실행 전 고정)

| 항목 | 값 |
|---|---|
| Baseline | Structure + `hybrid_doc`, N=50, RRF k=60, Scope ON, Top 5, 저장된 `index_text`·임베딩 |
| E4-a | 헤더 + `index_text`를 **BM25에만** 사용. Dense는 저장된 임베딩 |
| E4-b | 헤더 + `index_text`를 **BM25와 Dense 모두**에 사용. 같은 BGE-M3(`5617a9f6…`, batch 8, CUDA)로 메모리에서 재임베딩 |
| 헤더 `meta-header-v1` | `[문서정보] 문서번호: … \| 문서명: … \| 문서유형: … \| 증빙유형: CODE (EVIDENCE_TYPES 표시 이름) \| 제품: … \| Lot: … \| 변경번호: …` (NULL 칸은 생략) |
| 헤더 출처 | `documents` 행(읽기 전용)과 `app.master_data.EVIDENCE_TYPES`(import만, 수정 없음) |
| 헤더 제외 | 승인 상태, 공개 등급, 효력일, `raw_metadata`, `doc_key`, Gold 라벨, 직접 만든 한국어 별칭 |
| 평가 | Gold **dev 30건**만. holdout 18건·E2E test 6건 미사용 |
| 해시 | Gold xlsx `4561f263…7f1e42` · PDF 109건 집합 = DB `documents.sha256` 집합 `81eba435…c70c8` (일치) |

헤더 형식은 실행 전에 정했고, 결과를 본 뒤 바꾸지 않았습니다.
Notion 실행서의 E4 문맥 항목에 있던 버전·절 경로는 이번 승인 목록에 없어 넣지 않았습니다. 절 경로는 이미 청크 `index_text` 1,283/1,284개에 들어 있습니다.

## 결과 (2026-11-06, Structure, Scope ON, N=50)

| 조건 | Recall@5 | MRR@5 | nDCG@5 | 검색 p50 / p95 (ms) |
|---|---:|---:|---:|---:|
| Baseline | **0.6278** | **0.5811** | **0.5355** | 2.69 / 4.88 |
| E4-a (BM25 헤더) | 0.5667 | 0.5272 | 0.4974 | 2.73 / 4.62 |
| E4-b (BM25+Dense 헤더) | 0.5556 | 0.5189 | 0.4832 | 2.22 / 3.47 |

Baseline은 STEP 2 E2(Structure, 문서 RRF, Scope ON) 값과 같습니다(재현 확인).
지연시간은 질의 임베딩을 미리 계산한 뒤의 검색 단계만이며, 세 조건의 차이는 측정 잡음 수준입니다.

### 질의별 변화 (Baseline 대비)

| 조건 | Recall@5 개선 | Recall@5 악화 | nDCG@5 개선 | nDCG@5 악화 |
|---|---|---|---|---|
| E4-a | G010, G011, G027 | G004, G007, G018 | G010, G011, G013, G023, G026, G027 | G004, G007, G012, G015, G018, G021, G028 |
| E4-b | G027 | G004, G007, G018, G019 | G013, G015, G023, G026, G027 | G004, G006, G007, G010, G012, G016, G018, G019, G024, G028 |

### 부분집합

| 부분집합 | n | Baseline R / MRR / nDCG | E4-a | E4-b |
|---|---:|---|---|---|
| 식별자 질의 (질의에 식별자 포함) | 8 | 0.729 / 0.750 / 0.676 | 0.729 / 0.729 / 0.685 | 0.729 / 0.781 / 0.689 |
| Baseline 실패 질의 (E3 사전 분석 15건) | 15 | 0.256 / 0.336 / 0.231 | 0.333 / 0.354 / 0.272 | 0.278 / 0.343 / 0.250 |

### Recall@5 상한
정답이 5건을 넘는 질의: G020(7건) 상한 0.714, G026(6건) 상한 0.833. dev 30건의 Recall@5 평균 상한은 0.985입니다.

### 색인 비용

| 항목 | Baseline | E4-a | E4-b |
|---|---:|---:|---:|
| 헤더 생성 | — | 0.002초 | 0.002초 |
| BM25 색인 생성 (1,393청크) | 0.098초 | 0.136초 | 0.148초 |
| 재임베딩 | 없음 | 없음 | **27.39초** (1,393청크, RTX 4070 Laptop, CUDA peak 2.50GB) |
| 평균 청크 토큰 수 (BM25) | 119.5 | 150.7 | 150.7 |

## 원인 분석 (악화 질의)

- 헤더가 한 문서의 **모든 청크**에 같은 제목·유형 단어를 붙입니다. 질의의 넓은 단어(`validation` 303청크, `안정성` 103, `승인` 59, `결과`·`조사` 150·151)가
  제목에 그 단어가 있는 문서의 모든 청크와 맞으면서, 여러 문서가 BM25 상위로 올라오고 Dense와도 겹칩니다.
- 그 결과 RRF에서 한쪽 목록에서만 강했던 정답이 밀립니다. 예: G004 DOC-036은 BM25 1위로 그대로지만 Dense 상위 50 밖이라, 양쪽에 다 있는 다른 Validation 문서에 밀려 Top 5 밖으로 나갔습니다.
  G007 DOC-056은 BM25 4위 → 8위, G018 DOC-056·058은 23·24위 → 33·30위입니다.
- 반대로 문서 정체성을 묻는 질의에서는 도움이 됐습니다. G027(조사 기록과 CAPA 구분) DOC-072가 BM25 29위 → 4위입니다.
- 식별자 경합 질의 G008은 바뀌지 않았습니다(Recall@5 0). 헤더의 문서번호도 prefix 토큰 규칙을 그대로 따르기 때문입니다.

## 권고 (dev 30건 기준, 최종 성능 확정 아님)

| 대상 | 권고 | 이유 |
|---|---|---|
| E4-a (`meta-header-v1`, BM25만) | **제외** | 전체 Recall@5 −0.061, MRR@5 −0.054, nDCG@5 −0.038. 개선 3건 / 악화 3건이지만 악화 질의는 1.0 → 0으로 떨어짐 |
| E4-b (`meta-header-v1`, BM25+Dense) | **제외** | 전체 지표가 더 낮고, 재임베딩 비용(27초)이 추가됨 |
| 잠정 기본값 | **유지**: Structure + `hybrid_doc`, N=50, k=60 | 실행서 원칙("개선 없으면 기술 제외") |
| 메타데이터 문맥 보강이라는 방향 자체 | **보류** | 실패 질의 부분집합에서는 개선(E4-a Recall 0.256 → 0.333)이 있었음. 이 관찰을 바탕으로 헤더를 다시 설계하면 같은 dev로 튜닝하는 셈이라, 새 가설로 별도 승인받아 진행해야 하고 holdout 최종 평가 전까지 잠정으로만 다뤄야 함 |

n=30이라 질의 몇 건으로 결과가 바뀝니다. 통계 검정은 하지 않았습니다.

## 실행

```powershell
$env:PYTHONPATH = 'ai;backend'
$env:HF_HUB_OFFLINE = '1'
$gold = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName
python -m rag_e4 --env-file .env.rag-local --gold $gold --device cuda --cache hf_cache
```

원시 결과: `storage/rag/e4/e4-structure.json` (질의별 반환 문서·지표, 변화 목록, 부분집합, 비용, 해시). 재임베딩 캐시: `storage/rag/e4/cache/` (모두 Git 제외).

## 코드 변경
- `ai/rag_e4/`: `enrichment.py`(헤더), `experiment.py`(세 조건 실행·비교), `__main__.py`(실행·해시·비용 측정)
- `ai/rag_step2/corpus.py`: `CorpusDocument`에 `document_number`, `document_type`, `evidence_type_code` 추가(기본값 None, 읽기 전용 조회)
- `ai/rag_step2/retriever.py`: `Retriever`가 BM25 텍스트와 벡터를 따로 받을 수 있게 함. 기본 동작은 그대로이고, 스니펫은 항상 원문 `text`
- `ai/tests/test_rag_e4.py`: 8개 테스트
