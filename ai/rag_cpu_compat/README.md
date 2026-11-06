# BGE-M3 CPU 호환성·성능 실험 (검색 런타임 준비 STEP 1)

담당: 최윤지 · 실험일: 2026-11-06 · 기준 커밋: `origin/main` `0397bb0`

> 오프라인 실험 기록입니다. 검색 API·AI 서비스·라우터는 바꾸지 않습니다.
> 실험 DB는 **읽기 전용**으로만 읽었고, 운영 DB에는 접속하지 않았습니다. 저장된 임베딩을 다시 만들거나 덮어쓰지 않았습니다.

## 1. 목적

STEP 1 색인은 GPU(CUDA)에서 만들었습니다. 검색 런타임은 CPU(Docker Compose)에서 돌릴 예정이라, 다음을 확인했습니다.

1. CPU에서 고정 revision의 BGE-M3를 로드할 때 시간·메모리, 질의 1건 임베딩 지연
2. 저장된 GPU 청크 임베딩과 CPU에서 다시 만든 임베딩의 cosine similarity (1,393청크)
3. CPU 질의 임베딩으로 Gold dev 평가를 다시 돌렸을 때 GPU 결과와 같은지
4. 모델 태그가 왜 달라지는지, 기존 임베딩을 재사용할 수 있는지

## 2. 결론 (2026-11-06 승인)

- **기존 GPU 임베딩을 재사용합니다. CPU 재색인은 하지 않습니다.**
- 잠정 기본 검색 설정(Structure + `hybrid_doc`, N=50, Scope ON)에서 CPU 질의 결과가 GPU 기록과 **지표·Top 5 목록 모두 같았습니다 (30/30)**.
- 걸림돌은 **모델 태그**뿐입니다. 태그에 실행 장치와 torch 빌드가 들어가 CPU 태그가 저장된 태그와 다릅니다 (§6). `model_tag` 생성 규칙은 바꾸지 않고, 저장된 태그를 그대로 보존합니다.
- CPU 인코더와 저장된 임베딩의 호환성 검사는 **다음 STEP에서 구현**합니다. 판정 기준 후보: cosine similarity **0.9999** (채택 전).

## 3. 환경

| 항목 | CPU | GPU (비교 기준) |
|---|---|---|
| 장치 | Intel Core (Family 6 Model 170), 물리 16 / 논리 22코어, torch 스레드 16 (기본) · 4 (제한 실행) | NVIDIA GeForce RTX 4070 Laptop GPU |
| Python | 3.12.10 | 3.12.10 |
| torch | `2.11.0+cpu` (CUDA 사용 불가) | `2.11.0+cu128` |
| transformers / sentence-transformers | 5.22.1 / 5.7.0 | 5.22.1 / 5.7.0 |
| 모델 | `BAAI/bge-m3` revision `5617a9f61b028005a4858fdac845db406aefb181` (고정값 `PINNED_REVISION`), 오프라인 캐시 | 같음 |
| OS | Windows 11 호스트 (Docker 컨테이너 아님) | 같음 |

데이터: STEP 1 실험 DB 2개 (`auditflow_rag_structure` 1,393청크 · `auditflow_rag_fixed` 1,331청크, 문서 109건, 태그 `…:a294c9f1611c0820`, 오래된 행 0). Gold **dev 30건만** 사용 (holdout 미사용).

## 4. 측정 결과

### 4.1 모델 로드 · 메모리 · 질의 지연

| | CPU 16스레드 | CPU 4스레드 | GPU |
|---|---|---|---|
| 모델 로드 (probe 포함) | 6.58초 | 6.48초 | 34.35초 |
| 최대 메모리 (프로세스 RSS) | 1.99 GB | 1.99 GB | 3.41 GB (GPU 할당 2.28 GB) |
| 질의 1건 임베딩 (30건 × 3회 = 90회) | p50 49.8 / p95 57.8 / 최대 81.2 ms | p50 72.4 / p95 115.1 / 최대 138.5 ms | p50 16.8 / p95 23.7 / 최대 50.3 ms |
| 1,393청크 일괄 재임베딩 (메모리에서만) | 282.5초 (4.93청크/초), 최대 RSS 2.53 GB | 미측정 | 미측정 |

- 메모리는 0.05초 간격 RSS 샘플의 최댓값입니다 (GB = 10⁹ bytes).
- **CPU 로드 시간은 OS 파일 캐시가 데워진 상태의 값입니다** (직전 GPU 실행이 같은 모델 파일을 읽음). **Docker 컨테이너의 첫 기동(cold start, 가중치 2.2 GB를 디스크에서 읽음)은 측정하지 않았습니다.**
- 4스레드 실행은 CPU를 제한한 컨테이너를 흉내 낸 것일 뿐, 컨테이너 안에서 측정한 값이 아닙니다.

### 4.2 CPU/GPU 임베딩 유사도

| 비교 | 개수 | 최소 | p1 | p50 | 최대 |
|---|---:|---:|---:|---:|---:|
| 저장된 GPU 청크 벡터 vs CPU 재임베딩 (`index_text`) | 1,393 | 0.9999996 | 0.9999998 | 1.0 | 1.0000005 |
| GPU 질의 벡터 vs CPU 질의 벡터 | 30 | 0.9999998 | 0.9999998 | 1.0 | 1.0000004 |

0.9999 미만 0개, 0.999 미만 0개. 가장 낮은 청크: DOC-084#5, DOC-026#7, DOC-068#5 (모두 0.9999996 이상).

### 4.3 Gold dev 30건 (Recall@5 / MRR@5 / nDCG@5)

| 조건 | CPU 질의 | GPU 질의 (같은 날 재실행) | Top 5 일치 |
|---|---|---|---|
| **Structure `hybrid_doc` N=50 Scope ON (잠정 기본값)** | **0.6278 / 0.5811 / 0.5355** | 0.6278 / 0.5811 / 0.5355 | **30/30** |
| Structure `hybrid_doc` N=50 Scope OFF | 0.6111 / 0.5739 / 0.5224 | 같음 | 30/30 |
| Fixed `hybrid_doc` N=50 Scope ON | 0.5187 / 0.5039 / 0.4412 | 같음 | 30/30 |
| BM25·Dense 단독 (두 코퍼스, N=20/50/100, Scope OFF/ON 전부) | GPU와 같음 | | 30/30 |
| Fixed의 모든 조건 | GPU와 같음 | | 30/30 |
| Structure 청크 RRF `hybrid` N=50 Scope OFF (비교군) | 0.5194 / 0.4839 / 0.4459 | 0.5083 / 0.4728 / 0.4381 | 28/30 |
| Structure 청크 RRF `hybrid` N=50 Scope ON (비교군) | 0.5028 / 0.4939 / 0.4508 | 0.4917 / 0.4828 / 0.4429 | 28/30 |

- GPU 재실행 결과는 STEP 2 기록(`ai/rag_step2/README.md`)과 같습니다 (잠정 기본값 0.6278 / 0.5811 / 0.5355).
- **CPU 재색인을 가정한 비교** (CPU 질의 + CPU로 다시 만든 청크 벡터, 메모리에서만): Structure `hybrid_doc` Scope ON 0.6278 / 0.5811 / 0.5355로 같고, Top 5 목록은 28/30 일치 (다른 2건도 지표는 같음).

### 4.4 청크 RRF(`hybrid`) 차이의 원인

차이가 난 질의는 G014·G027 두 건입니다. BM25·Dense 단독 Top 5는 같았고, Dense **청크** 순위의 11위·25위에서 순서가 바뀌었습니다.
바뀐 청크는 **본문이 완전히 같은 중복 청크**입니다 (DOC-072#11 = DOC-076#11, DOC-072#12 = DOC-075#12; `index_text` 동일, 저장 벡터 cosine 1.0000000).
점수가 정확히 같아 1e-7 수준의 연산 차이로 순서가 정해지고, 청크 RRF가 그 순위를 그대로 반영해 결과가 달라졌습니다. **CPU 호환성 문제가 아니라 동점 처리 문제**이며, 잠정 기본값(`hybrid_doc`, 문서 단위로 먼저 묶음)은 영향을 받지 않았습니다. 중복 청크의 동점 처리는 별도 개선 과제로 두고 이번에는 바꾸지 않았습니다.

## 5. 기존 임베딩 재사용 판단

| 확인 | 결과 |
|---|---|
| 벡터 차이 | 청크·질의 모두 cosine 0.9999996 이상 |
| 검색 결과 | 잠정 기본값에서 지표·Top 5 목록 GPU와 동일 |
| 재색인 효과 | CPU로 다시 만들어도 잠정 기본값 지표는 같음 → 재색인으로 얻는 것이 없음 |
| 결정 | **기존 GPU 임베딩 재사용, CPU 재색인 안 함** |

## 6. 모델 태그 불일치 원인

`EmbeddingSpec.model_tag` = `model_id@revision:` + 모든 spec 필드(JSON)의 SHA-256 앞 16자 (`ai/rag_step1/embedding.py`).
spec에는 `device`와 `sentence_transformers_version`·`transformers_version`·`torch_version`이 들어 있습니다.

| 실행 | `device` | `torch_version` | 태그 |
|---|---|---|---|
| STEP 1 색인 (저장됨) | `cuda` | `2.11.0+cu128` | `…:a294c9f1611c0820` |
| CPU | `cpu` | `2.11.0+cpu` | `…:dee1435dec11f33f` |

CPU spec에서 **`device`·`torch_version` 두 값만** 저장 당시 값으로 바꾸면 저장된 태그가 정확히 다시 나옵니다 (`run.json`의 `stored_tag_reproduced_from_cuda_fields: true`, 테스트 `test_rag_cpu_compat.py`). 즉 모델·revision·차원·정규화·dtype·max_tokens·batch_size는 같고, 태그 차이는 실행 환경 값 때문입니다.
지금 검색 코퍼스 로더는 **실행 중인 인코더의 태그**로 청크를 찾으므로, 그대로 CPU에서 돌리면 코퍼스를 찾지 못해 검색이 503이 됩니다.

### 다음 STEP의 정책 (이번 PR에서는 구현하지 않음)
- `model_tag` 생성 규칙은 **바꾸지 않습니다** (바꾸면 저장된 태그와 영영 맞지 않게 됨). 저장된 GPU 태그를 보존합니다.
- 코퍼스는 **저장된 태그를 설정으로 지정**해 읽습니다.
- 인코더 호환성은 실행 환경 값을 뺀 필드(model_id, revision, dimension, normalize, dtype, max_tokens)로 비교하고, 시작할 때 저장된 청크 몇 개를 다시 임베딩해 **cosine ≥ 0.9999 (후보 기준, 채택 전)**일 때만 검색을 엽니다. 실패하면 503(fail-closed).
- probe가 실패할 때(모델·revision 변경 등)만 재색인을 검토합니다.

## 7. 한계

- **Docker cold start 미측정.** 로드 시간은 호스트·OS 캐시가 데워진 상태입니다. 컨테이너(리눅스, CPU 제한, 첫 기동)의 로드 시간·지연·메모리는 AI 컨테이너를 만들 때 측정해야 합니다.
- 측정은 각 1회 실행입니다 (질의 지연은 30건 × 3회). 다른 작업이 없는 상태에서 순서대로 실행했지만 반복 측정 분산은 보지 않았습니다.
- Gold **dev 30건**만 사용했습니다. holdout 18건은 열지 않았습니다. 잠정 기본값은 dev 결과로 정한 값이며 확정 성능이 아닙니다.
- 청크 재임베딩은 Structure만 했습니다 (Fixed는 질의 평가만).
- 측정 지연은 질의 임베딩만입니다. 검색 단계(점수 계산·융합) 지연은 STEP 2 기록을 참고하세요.
- 본문 페이지 출처(JSON 폴더 / `document_pages` DB)는 이 실험과 무관하며 **결정하지 않았습니다**.

## 8. 재현 방법 (PowerShell, worktree 루트)

```powershell
# 1) CPU 전용 venv (GPU venv와 분리). torch는 CPU 빌드
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "torch==2.11.0" --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install "transformers==5.22.1" "sentence-transformers==5.7.0" "numpy>=2,<3" `
  "sqlalchemy>=2.0,<2.1" "psycopg[binary]>=3.2,<4" "pgvector>=0.3,<1" "psutil>=6,<8" "openpyxl>=3.1,<4" `
  "pymupdf>=2.1,<3" "alembic>=1.13,<2" "setuptools<82"

# 2) 공통 설정. hf_cache에 고정 revision 모델이 있어야 함 (STEP 1 README). .env.rag-local은 STEP 1과 같은 파일
$env:PYTHONPATH = 'ai;backend'; $env:HF_HUB_OFFLINE = '1'; $env:PYTHONUTF8 = '1'
$gold = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName

# 3) CPU 실행 (+ Structure 청크 재임베딩 비교, 메모리에서만). 약 6분
$env:CUDA_VISIBLE_DEVICES = ''
.\.venv\Scripts\python.exe -m rag_cpu_compat run --device cpu --env-file .env.rag-local --gold $gold `
  --out storage/rag/cpu-compat/cpu --reembed structure
#    4스레드 제한 실행 (선택)
.\.venv\Scripts\python.exe -m rag_cpu_compat run --device cpu --threads 4 --experiment structure `
  --env-file .env.rag-local --gold $gold --out storage/rag/cpu-compat/cpu-4threads

# 4) GPU 기준 실행: STEP 1의 CUDA venv로 같은 코드 실행
<STEP 1 CUDA venv>\Scripts\python.exe -m rag_cpu_compat run --device cuda --env-file .env.rag-local --gold $gold `
  --out storage/rag/cpu-compat/gpu

# 5) 비교
.\.venv\Scripts\python.exe -m rag_cpu_compat compare --cpu storage/rag/cpu-compat/cpu `
  --gpu storage/rag/cpu-compat/gpu --out storage/rag/cpu-compat/compare.json
```

- 결과 파일(`run.json`, `e1-*.json`, `e2-*.json`, 질의 벡터 `.npy`, `compare.json`)은 `storage/`(git 제외)에 남고 커밋하지 않습니다.
- 실험 DB 연결은 `rag_step2.corpus.load_corpus`(`default_transaction_read_only=on`, 격리 DB 이름 확인)만 씁니다. 코퍼스는 실행 중인 인코더 태그가 아니라 **저장된 태그**(`STORED_TAG`)로 읽습니다.
- 위 측정은 `0397bb0`에서 실행했습니다. 이후 정리(상수 이름, `compare`의 질의 순서 확인·기본값 요약 추가)는 측정 로직을 바꾸지 않았고, `compare`를 다시 실행해 같은 결과를 확인했습니다.

## 9. 파일

| 파일 | 내용 |
|---|---|
| `__main__.py` | `run`: 모델 로드·질의 지연·저장 태그로 코퍼스 읽기·E1/E2·(선택) 청크 재임베딩 비교. `compare`: CPU/GPU 질의 벡터 cosine, 조건별 지표·Top 5 일치, 잠정 기본값 요약 |
| `../tests/test_rag_cpu_compat.py` | 저장 태그 재현, 장치·torch 빌드만으로 태그가 달라짐, 백분위, Top 5 일치 계산, `compare` (모델·DB 없이) |
