# Advanced RAG STEP 2 — Baseline Hybrid Retrieval (오프라인 dev 평가)

기준 커밋: `origin/main` `4948560` (PR #37 병합). STEP 1의 두 실험 DB를 **읽기 전용**으로 재사용합니다.
DB 모델·마이그레이션·공통 contracts는 수정하지 않습니다.

> **이 모듈은 검색 API가 아닙니다.** `POST /api/v1/search`는 구현하지 않았습니다.
> 검색 ACL 허용 범위의 형식이 TBD(contracts §5-A, §9)라서 **ACL을 적용하지 않으며**, 모든 결과 파일에
> `offline_no_acl: true`를 기록합니다. ACL이 확정되기 전에는 이 검색기를 사용자에게 공개하지 않습니다.

## 구성

| 파일 | 역할 |
|---|---|
| `corpus.py` | 실험 DB 읽기 전용 로더. `default_transaction_read_only=on` 세션, STEP 1 `current_rows`와 같은 해시·모델·청커 조건, 오래된/다른 실험 행이 있으면 거부 |
| `tokenizer.py` | 식별자 보존 + 한글 2-gram (`id-prefix+hangul-bigram-v1`), 외부 형태소 분석기 없음 |
| `ranking.py` | Okapi BM25(k1=1.2, b=0.75, 비음수 idf) · Dense 내적(L2 정규화 → cosine) · RRF(k=60). 동점은 위치 순으로 결정적 |
| `scope.py` | contracts §5-A 범위 규칙과 Gold `metadata_filters` → 범위 변환 |
| `retriever.py` | 범위 필터를 먼저 적용 → 청크 순위 → 문서 버전별 1건(최상위 청크가 대표) → Top 5 |
| `experiments.py` | E1(검색기 비교, 후보 깊이 민감도), E2(Scope OFF/ON). dev 이외 질의는 검색 전에 거부 |
| `__main__.py` | 모델 1회 로드, dev 30개 질의 임베딩을 미리 계산, 코퍼스별 `e1-*.json`·`e2-*.json` 저장 |

`rag_step1/gold.py`에는 선택 열 `query_type`, `metadata_filters`를 dev 행에서만 읽도록 추가했습니다.
holdout 행은 여전히 `split`과 `query_id`만 확인하고 다른 칸은 파싱하지 않습니다.

## 설계 결정 (2026-11-06 승인)

| # | 결정 |
|---|---|
| 1 | 오프라인 E1/E2에서만 ACL 미적용, `offline_no_acl=true` 기록. Release Gate의 `disclosure_class_acl`(외부 공개용)은 검색 ACL로 쓰지 않음 |
| 2 | Gold `metadata_filters` 중 `product_id`·`lot_id`·`change_id`만 `product_code`·`lot_code`·`change_number` 범위로 적용. `approval_status`(§5-A 판단 경계상 금지)와 `document_role`(계약 범위 아님)은 적용하지 않고 결과 파일에 기록 |
| 3 | 범위: `ai/rag_step2/` 오프라인 검색기와 E1/E2까지 |
| 4 | 한국어는 2-gram baseline |
| 5 | BM25는 `index_text`(Dense와 같은 필드), snippet은 원문 `text` |
| 6 | 후보 깊이 N=50 기본, N=20/50/100 민감도 |
| 7 | E2E 시나리오(#39)는 라벨 확정 전 사용하지 않음. test 6건은 열람하지 않음 |

### 범위 규칙 (§5-A)
범위 값이 NULL이면 그 항목은 필터하지 않습니다. 값이 있으면 `문서 값 = 범위 값 OR 문서 값 IS NULL`인 문서만
후보가 됩니다. 승인 상태·공개 등급·유효성·부서·소유 부서로는 거르지 않습니다.

### Hybrid 두 가지
- `hybrid`: **청크 순위**에 RRF를 적용한 뒤 문서로 묶습니다 (계획한 baseline).
- `hybrid_doc`: 각 순위를 **먼저 문서로 묶은 뒤** 문서 순위에 RRF를 적용합니다. 1차 dev 실행에서 G001(structure)의
  정답 DOC-021이 BM25 1위·Dense 2위인데 `hybrid`에서 8위 청크로 밀린 것을 확인했습니다. BM25 최상위 청크(#2)와
  Dense 최상위 청크(#11·#0)가 달라 한 문서의 근거가 여러 청크로 나뉘었기 때문입니다. 이를 비교하려고 **dev 결과를 본 뒤
  추가한 변형**입니다.

### 다음 실험의 잠정 기본값 (2026-11-06 결정)
- **Structure-aware 코퍼스 + 문서 RRF(`hybrid_doc`)**, N=50, RRF k=60을 다음 실험(E3/E4)의 **잠정** 기본값으로 둡니다.
- 청크 RRF(`hybrid`)는 비교군으로 계속 측정합니다.
- dev 30건 결과로 정한 잠정값이며 확정 성능이 아닙니다. holdout 최종 평가 전에는 바뀔 수 있습니다.

### 계약 상태 (origin/main `3cc8fb2` 기준, #47 반영)
역할 값(§1)과 §5-A 검색 권한 원칙(담당 부서·부서 매핑이 아니라 사용자 권한과 문서 공개 등급으로 계산, 공개 등급만으로
허용하지 않음)은 CONFIRMED입니다. **허용 범위의 형식은 아직 TBD(§9)**라서 이 모듈은 ACL을 적용하지 않습니다.
부서·소유 부서로 결과를 거르지 않는 현재 동작은 이 원칙과 맞습니다.

## 실행 (PowerShell, worktree 루트)

STEP 1과 같은 venv·패키지를 사용합니다. 새 패키지는 없습니다.

```powershell
$env:PYTHONPATH = 'ai;backend'
$env:HF_HUB_OFFLINE = '1'   # 이미 받은 hf_cache만 사용
$gold = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName
python -m rag_step2 --env-file .env.rag-local --gold $gold --device cuda --cache hf_cache --out storage/rag/step2
```

`.env.rag-local`에는 STEP 1 README의 `RAG_STRUCTURE_DATABASE_URL`, `RAG_FIXED_DATABASE_URL`이 필요합니다.
모델 태그에 실행 장치가 들어가므로 STEP 1 적재와 같은 `--device cuda`로 실행해야 코퍼스를 찾습니다.

## 실제 측정 결과 (2026-11-06)

조건: Gold **dev 30건**만 사용(holdout 18건·E2E 시나리오 미사용), 모든 dev 질의에 정답이 있음(answerable 30).
BGE-M3 `5617a9f6…b181`, 태그 `…:a294c9f1611c0820`, Structure 1,393청크 / Fixed 1,331청크, 문서 109건.
Windows 11, RTX 4070 Laptop GPU, PostgreSQL 16/pgvector 0.8.7 (`auditflow-rag-step1` 컨테이너), git `4948560` + 이 변경.
지연시간은 질의 임베딩을 미리 계산한 뒤의 **검색 단계만**(점수 계산·융합·문서 묶기) 측정한 Python 단일 프로세스 값입니다.
질의 임베딩(GPU, 1건씩)은 p50 22.1ms / p95 40.2ms, 모델 로드 16.6초(캐시 사용)였습니다.

### E1 — 검색기 비교 (Scope OFF, N=50)

| 코퍼스 | 모드 | Recall@5 | MRR@5 | nDCG@5 | p50 / p95 (ms) |
|---|---|---:|---:|---:|---:|
| Structure | BM25 | 0.5250 | 0.5306 | 0.4693 | 1.49 / 3.22 |
| Structure | Dense | 0.5556 | 0.4394 | 0.4284 | 0.96 / 1.50 |
| Structure | Hybrid (청크 RRF) | 0.5083 | 0.4728 | 0.4381 | 2.50 / 4.01 |
| Structure | Hybrid (문서 RRF) | **0.6111** | **0.5739** | **0.5224** | 2.68 / 4.30 |
| Fixed | BM25 | 0.4806 | 0.4372 | 0.3863 | 1.27 / 2.34 |
| Fixed | Dense | 0.4417 | 0.4189 | 0.3839 | 0.80 / 1.08 |
| Fixed | Hybrid (청크 RRF) | **0.5500** | 0.4633 | **0.4317** | 2.05 / 3.90 |
| Fixed | Hybrid (문서 RRF) | 0.4853 | **0.4972** | 0.4283 | 2.20 / 3.80 |

### 후보 깊이 민감도 (Scope OFF, Recall@5 / MRR@5 / nDCG@5)

| 코퍼스 | 모드 | N=20 | N=50 | N=100 |
|---|---|---|---|---|
| Structure | BM25 · Dense | N과 무관 (위 값과 동일) | | |
| Structure | Hybrid (청크) | 0.5528 / 0.4850 / 0.4552 | 0.5083 / 0.4728 / 0.4381 | 0.5131 / 0.4856 / 0.4452 |
| Structure | Hybrid (문서) | 0.5778 / 0.5311 / 0.4929 | 0.6111 / 0.5739 / 0.5224 | 0.6111 / 0.5739 / 0.5224 |
| Fixed | BM25 · Dense | N과 무관 (위 값과 동일) | | |
| Fixed | Hybrid (청크) | 0.5472 / 0.4650 / 0.4345 | 0.5500 / 0.4633 / 0.4317 | 0.5611 / 0.4744 / 0.4395 |
| Fixed | Hybrid (문서) | 0.4853 / 0.5050 / 0.4313 | 0.4853 / 0.4972 / 0.4283 | 0.4853 / 0.4972 / 0.4283 |

BM25·Dense 단독은 상위 20청크 안에서 이미 문서 Top 5가 정해져 N에 따라 변하지 않았습니다.

### E2 — Scope OFF vs ON (N=50)

| 코퍼스 | 모드 | OFF R / MRR / nDCG | ON R / MRR / nDCG |
|---|---|---|---|
| Structure | BM25 | 0.5250 / 0.5306 / 0.4693 | 0.5583 / 0.5372 / 0.4829 |
| Structure | Dense | 0.5556 / 0.4394 / 0.4284 | 0.5556 / 0.4856 / 0.4590 |
| Structure | Hybrid (청크) | 0.5083 / 0.4728 / 0.4381 | 0.4917 / 0.4828 / 0.4429 |
| Structure | Hybrid (문서) | 0.6111 / 0.5739 / 0.5224 | 0.6278 / 0.5811 / 0.5355 |
| Fixed | BM25 | 0.4806 / 0.4372 / 0.3863 | 0.4806 / 0.4372 / 0.3863 |
| Fixed | Dense | 0.4417 / 0.4189 / 0.3839 | 0.4417 / 0.4272 / 0.3905 |
| Fixed | Hybrid (청크) | 0.5500 / 0.4633 / 0.4317 | 0.5778 / 0.4756 / 0.4486 |
| Fixed | Hybrid (문서) | 0.4853 / 0.4972 / 0.4283 | 0.5187 / 0.5039 / 0.4412 |

- **범위 때문에 정답이 제외된 사례: 0건** (두 코퍼스·모든 모드). **Gold dev 30건 기준**이며, ACL을 적용하지 않은
  범위 필터만의 결과입니다. **ACL 검증 결과가 아닙니다.** 질의별 제외 문서 수는 0 / 5 / 11건 중 하나입니다.
- 범위 필터가 없는 질의 4건: `{}` 1건, 비계약 키만 있는 질의 3건(`document_role` 2, `approval_status` 1 — 적용하지 않음).
- Structure Hybrid(청크)는 ON에서 Recall이 내려갔습니다. G001에서 정답이 제외되지 않았는데도 Top 5 밖으로 밀렸습니다.
  범위가 청크 목록 구성을 바꾸면서 청크 RRF 순위가 흔들린 것으로 보이며, 문서 RRF에서는 같은 현상이 없었습니다.

### 해석 한계
- n=30이라 질의 몇 건의 차이로 순위가 바뀝니다. N=50 쌍 비교: Structure 문서 RRF vs 청크 RRF Recall 5승 1패 24무,
  Fixed 3승 4패 23무. **어느 Hybrid 변형이 낫다고 결론 내리지 않습니다.** 통계적 유의성은 검정하지 않았습니다.
- 두 코퍼스는 청크 수·경계가 달라 코퍼스 간 비교는 청커 영향과 검색기 영향이 섞여 있습니다.
- 지연시간은 1.4천 청크 메모리 계산 기준이며 운영 API 응답 시간이 아닙니다.
- Recall@5 = 0인 질의(N=50): Structure BM25 10 / Dense 9 / 청크 RRF 10 / 문서 RRF 6, Fixed 10 / 12 / 8 / 9.
  Reranker·질의 확장·형태소 분석기는 다음 단계 후보입니다(미구현).

원시 결과: `storage/rag/step2/e1-{structure,fixed}.json`, `e2-{structure,fixed}.json` (Git 제외).
각 파일에 설정, 질의별 반환 문서·정답·지표, 범위·비적용 키·제외 문서, 실행 커밋이 들어 있습니다.

## 테스트

```powershell
$env:PYTHONPATH = 'ai;backend'
python -m pytest ai/tests -q -p no:cacheprovider          # RAG_TEST_STRUCTURE_DATABASE_URL 지정 시 DB 테스트 포함
python -m pytest tests/backend/rules/test_context_checker.py -q -p no:cacheprovider
```

- `test_rag_step2.py`: 토크나이저 식별자 보존, BM25 수식, Dense·RRF 결정성, 범위 NULL 규칙, Gold 키 변환,
  문서 버전별 1건, 문서 RRF, top_k·depth 검증, holdout 검색 전 거부, Gold 선택 열(dev만)
- `test_rag_step2_corpus.py` (test DB): 원문 `text`·`index_text`·범위 로드, 해시 변경·다른 모델 태그 거부,
  읽기 전용 세션의 쓰기 거부, 실험 DB가 아닌 URL은 접속 전 거부

## 미구현 / 다음 단계
- 검색 API(`POST /api/v1/search`), ACL, Action Item 상태(`ASSIGNED`·`COLLECTING`) 확인, `SEARCH_EXECUTED` 기록
- `snippet`은 대표 청크 원문 앞 200자이며 `page`는 청크 시작 페이지입니다. §5-A의 "그 페이지 원문 일부"를 정확히
  맞추려면 API 단계에서 `document_pages` 기준으로 다시 정해야 합니다.
- Gold holdout 최종 평가, E2E dev 9건 보조 평가(라벨 확정 후)
