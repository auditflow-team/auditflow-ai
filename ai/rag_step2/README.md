# Advanced RAG STEP 2 — Baseline Hybrid Retrieval (오프라인 dev 평가)

기준 커밋: `origin/main` `4948560` (PR #37 병합). STEP 1의 두 실험 DB를 **읽기 전용**으로 재사용합니다.
DB 모델·마이그레이션·공통 contracts는 수정하지 않습니다.

> **현재 위치 (2026-11-09):** 이 모듈의 검색기(`corpus`·`tokenizer`·`ranking`·`scope`·`retriever`)는 검색 서비스
> (`ai/rag_service`, `backend/app/search`)와 **Gold v2 E0 기준선**([rag_gold_v2](../rag_gold_v2/README.md))이 함께 쓰는 검색 엔진입니다.
> 이 README의 E1/E2 실험은 **Gold Set v1** 시기 기록이며 v2 결과와 비교하지 않습니다.
>
> 오프라인 실험 경로(`experiments.py`·`__main__.py`)는 ACL을 적용하지 않고 결과 파일에 `offline_no_acl: true`를 기록합니다.
> 사용자에게 보이는 검색은 `rag_service`가 검색 ACL 허용 문서로 후보를 먼저 거릅니다.

## 구성

| 파일 | 역할 |
|---|---|
| `corpus.py` | 실험 DB 읽기 전용 로더. `default_transaction_read_only=on` 세션, STEP 1 `current_rows`와 같은 해시·모델·청커 조건, 오래된/다른 실험 행이 있으면 거부 |
| `tokenizer.py` | 식별자 보존 + 한글 2-gram (`id-prefix+hangul-bigram-v1`), 외부 형태소 분석기 없음 |
| `ranking.py` | Okapi BM25(k1=1.2, b=0.75, 비음수 idf) · Dense 내적(L2 정규화 → cosine) · RRF(k=60). 동점은 위치 순으로 결정적 |
| `scope.py` | contracts §5-A 범위 규칙과 Gold `metadata_filters` → 범위 변환 |
| `retriever.py` | 범위 필터를 먼저 적용 → 청크 순위 → 문서 버전별 1건(최상위 청크가 대표) → Top 5 |
| `experiments.py` | (v1 시기) E1(검색기 비교, 후보 깊이 민감도), E2(Scope OFF/ON). dev 이외 질의는 검색 전에 거부. HTTP E2E의 `--offline-expected`(`e1-structure.json`) 형식이 이 출력이라 유지 |
| `__main__.py` | (v1 시기) 모델 1회 로드, dev 30개 질의 임베딩을 미리 계산, 코퍼스별 `e1-*.json`·`e2-*.json` 저장 |

`rag_step1/gold.py`에는 선택 열 `query_type`, `metadata_filters`를 dev 행에서만 읽도록 추가했습니다.
holdout 행은 여전히 `split`과 `query_id`만 확인하고 다른 칸은 파싱하지 않습니다.

## 설계 결정 (2026-11-06 승인)

| # | 결정 |
|---|---|
| 1 | 오프라인 E1/E2에서만 ACL 미적용, `offline_no_acl=true` 기록. Release Gate의 `disclosure_class_acl`(외부 공개용)은 검색 ACL로 쓰지 않음 |
| 2 | Gold `metadata_filters` 중 `product_id`·`lot_id`·`change_id`만 `product_code`·`lot_code`·`change_number` 범위로 적용. `approval_status`(§5-A 판단 경계상 금지)와 `document_role`(계약 범위 아님)은 적용하지 않고 결과 파일에 기록 (Gold v1에 있던 키. v2 Dev30에는 이 세 키 외의 키가 없음) |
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

### 기본 검색 구성
- **Structure-aware 코퍼스 + 문서 RRF(`hybrid_doc`)**, N=50, RRF k=60. 2026-11-06 Gold v1 dev 결과로 잠정 채택했고,
  2026-11-09부터 Gold v2 Dev30 **E0 기준선**의 구성입니다 ([ADR-012](../../docs/architecture-decisions.md#adr-012-gold-set-v2-e0를-검색-평가-공통-기준선으로-사용)).
- dev 결과로 정한 값이며 확정 성능이 아닙니다. holdout 최종 평가 전에는 바뀔 수 있습니다.

### 계약 상태 (origin/main `3cc8fb2` 기준, #47 반영)
역할 값(§1)과 §5-A 검색 권한 원칙(담당 부서·부서 매핑이 아니라 사용자 권한과 문서 공개 등급으로 계산, 공개 등급만으로
허용하지 않음)은 CONFIRMED입니다. **허용 범위의 형식은 아직 TBD(§9)**라서 이 모듈은 ACL을 적용하지 않습니다.
부서·소유 부서로 결과를 거르지 않는 현재 동작은 이 원칙과 맞습니다.

## 실행 (PowerShell, worktree 루트) — v1 시기 E1/E2 러너

STEP 1과 같은 venv·패키지를 사용합니다. 새 패키지는 없습니다. 현재 기준선 평가는 `python -m rag_gold_v2`를 쓰세요.

```powershell
$env:PYTHONPATH = 'ai;backend'
$env:HF_HUB_OFFLINE = '1'   # 이미 받은 hf_cache만 사용
$gold = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName
python -m rag_step2 --env-file .env.rag-local --gold $gold --device cuda --cache hf_cache --out storage/rag/step2
```

`.env.rag-local`에는 STEP 1 README의 `RAG_STRUCTURE_DATABASE_URL`, `RAG_FIXED_DATABASE_URL`이 필요합니다.
모델 태그에 실행 장치가 들어가므로 STEP 1 적재와 같은 `--device cuda`로 실행해야 코퍼스를 찾습니다.

## Gold Set v1 시기 측정 기록 (2026-11-06, 비교 기준 아님)

2026-11-06에 **Gold Set v1** dev 30건으로 E1(검색기 비교·후보 깊이 민감도)과 E2(Scope OFF/ON)를 측정했습니다.
그 결과로 Structure + `hybrid_doc`(N=50, RRF k=60)를 기본 구성으로 정했습니다(위 "Hybrid 두 가지").
Gold v1 → v2(PR #99)에서 질문·정답이 모두 바뀌었으므로 당시 수치는 이 README에서 지웠습니다.
원래 표는 Git 이력(커밋 `0329e32`의 이 파일)에서 볼 수 있습니다. **현재 비교 기준은 Gold v2 Dev30 E0입니다**
([rag_gold_v2/README.md](../rag_gold_v2/README.md)).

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

## 이후 구현된 것 / 남은 것
- 검색 API와 ACL 적용은 `ai/rag_service`·`backend/app/search`에서 구현했습니다 (ai/README.md "검색 서비스" 참고).
- Gold holdout 최종 평가는 아직 실행하지 않았습니다.
