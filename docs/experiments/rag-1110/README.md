# RAG 11/10 실험 공유 — B0~B4 비교와 Qwen3-Embedding-0.6B(B4) 재현 안내

> SIMULATION / NOT FOR REGULATORY USE — 합성 문서 109건 기반 실험 기록입니다.
> 작성: 최윤지(`bblue6`, RAG 담당) · 2026-11-11 · 실험 공유 브랜치 `experiment/rag-1110-repro-share` (main 병합 대상 아님)

이 폴더는 2026-11-10에 실행한 RAG 비교 실험(E15~E18)의 **설정·결과 원본 사본**과 재현 안내입니다.
목적은 예림님 로컬 GPU에서 **기존 B4(Qwen3-Embedding-0.6B + DBSF) 결과를 먼저 재현**하는 것입니다.
Qwen3-Embedding-4B 실험은 이 브랜치에 구현되어 있지 않습니다(미구현). 재현을 마친 뒤 예림님이 별도로 진행합니다.

- 결과 파일은 실행 당시 `storage/`(Git 제외)에 있던 파일을 **바이트 그대로** 복사했습니다. 재계산·수정한 값은 없습니다.
  예외는 `dev30-b4-top5.json` 하나로, 기존 리포트에서 Top5만 그대로 뽑은 파일입니다(아래 §2).
- 이 폴더의 `.gitattributes`는 `* -text`입니다. 실험 코드가 입력 파일의 SHA-256을 고정 대조하므로 줄바꿈을 바꾸면 안 됩니다.

## 1. B0~B4 정의 (E18 기준)

**B0~B4라는 이름은 E18(`final_holdout.py`) 기준입니다.** 같은 날 다른 실험에서는 같은 이름이 다른 뜻으로 쓰였습니다.

| E18 이름 | 구성 | E16 (`ce5.py`) | E17 (`f01.py`) |
|---|---|---|---|
| B0 | BM25 + BGE-M3 + RRF k=60, CE 없음 | A.base | F0 |
| B1 | BM25 + BGE-M3 + DBSF, CE 없음 | C.base | R2 |
| B2 | BGE-M3 + RRF Top10 → bge-reranker-v2-m3 → CE-RRF@10 | B.cerrf | — |
| B3 | BGE-M3 + DBSF Top10(CE 입력 선정만) → CE-RRF@10 | C.cerrf | — |
| **B4** | **BM25 + Qwen3-Embedding-0.6B fp32 + DBSF, CE 없음** | E.base | **F1** |

- 근거: `ai/rag_gold_v2/final_holdout.py` 10–15행, `ARMS`(45행), `e18-final-holdout/config.json`의 `arms`·`e16_equivalent` 키.
- ⚠ E13(`fusion.py`)의 B1~B4는 **정규화 방식** 이름입니다(B3 = DBSF, B4 = TMM). E14(`challenge_eval.py`)는 B0·B3만 씁니다.
  E18 B1·B3·B4의 "DBSF"는 E13 B3 구현을 그대로 쓴 것입니다.
- B4는 E16 결과를 본 뒤 찾은 **사후 발견(탐색적) 조합**입니다.

## 2. 폴더 구성

| 경로 | 실험 | 원본 생성 시각 (UTC) | 내용 |
|---|---|---|---|
| `inputs/challenge_set_approved_v1.0.csv` | 입력 | — | Challenge v1.0 13문항(승인본). 원래 위치 `ai/rag_challenge_set/approved/`(별도 브랜치, 아직 main에 없음) |
| `e15-exp-c/` | E15 Dense 교체 (C0 BGE / C1 Qwen fp32 / C1h fp16, RRF) | 2026-11-10 06:01 | `config.json`(+`.sha256`), `C1-vectors.meta.json`, `exp-c-report.json` |
| `e16-exp-ce5/` | E16 5개 파이프라인 A~E | 2026-11-10 06:21 | `config.json`(+`.sha256`), `ce5-report.json` |
| `e17-exp-f01/` | E17 B4 재현·분석 (F0/F1/R1/R2) | 2026-11-10 06:30 | `config.json`(+`.sha256`), `f01-report.json` |
| `e18-final-holdout/` | E18 B0~B4 최종 비교 | 2026-11-10 06:53 | `config.json`(+`.sha256`), `final-report.json`, `FINAL-REPORT.md`(v2 정정판), `SHA256SUMS`, `backup/FINAL-REPORT.v2.md.sha256` |
| `e18-visualization/paired_bootstrap_scope_on.csv` | E18 사후 시각화 | 2026-11-10 09:11 | Scope ON 대응 비교 재계산(seed 20261110). **원본 통계가 아닌 보조 자료** |
| `dev30-b4-top5.json` | 추출 | 2026-11-11 | Dev30 30문항 × Scope OFF/ON의 B4 Top5 문서 ID |

- `e18-final-holdout/SHA256SUMS`의 `FINAL-REPORT.md` 값(`3711b5f5…`)은 v1 기준입니다. 현재 파일은 v2 정정판이고 해시는 `backup/FINAL-REPORT.v2.md.sha256`과 같습니다.
- `dev30-b4-top5.json`은 `final-report.json`의 `per_query.dev30.<qid>.<scope>.B4.ranking[:5]`를 그대로 옮긴 것입니다. 옮길 때 `f01-report.json`의 `F1`, `ce5-report.json`의 `E.base` Top5와 60건 모두 같은지 확인했습니다.

### 통계 결과 위치

- **Sign Test p**와 **Bootstrap 95% CI**: `e18-final-holdout/final-report.json` → `summary.<dev30|challenge13|holdout18>.<off|on>.pairs["B0->Bx"].<지표>`
  의 `delta`, `better`, `worse`, `sign_test_p`, `bootstrap95_delta`. E17은 `f01-report.json`의 `pairs["F0->F1"]` 등.
- 구현: `ai/rag_gold_v2/fusion.py`
  - `sign_test`(177행): 동점 제외, 정확 이항, 양측 `min(1, 2·Σ_{i≤min(W,L)} C(n,i)/2ⁿ)`
  - `bootstrap_ci`(184행): 10,000회, seed 0, 문항 단위 복원추출, percentile 2.5/97.5
  - `paired_compare`(191행): Δ = Bx − B0
- Bootstrap p-value는 계산하지 않았습니다. 유의수준 α는 코드에 없고, 다중비교 보정도 하지 않았습니다. 최소 p = 0.125이며 유의한 차이는 없습니다.

## 3. 재현 범위

- **실행 대상:** E17 `f01.py run`. F1이 B4입니다. Dev30 + Challenge13만 읽고 **Holdout18은 읽지 않습니다**.
- **Holdout18 제외:** Holdout18 결과(`final-report.json`의 `holdout18`)는 기존 비교 기록으로만 둡니다.
  - Holdout18은 이미 두 번 사용했습니다(E5, E18).
  - 4B 실험에서도 Holdout18을 평가하거나 보고 조정하지 않습니다.
- **`final_holdout.py`(E18):** 기록용으로 공유하지만 실행하지 않습니다. 이 코드는 Holdout18을 읽습니다.
- **E15·E16 재실행 불필요:** f01 실행에는 두 실험의 결과 파일만 입력으로 씁니다.

## 4. 환경 조건

| 항목 | 값 | 근거 |
|---|---|---|
| OS | **Windows** | preflight가 Windows API(`GetSystemPowerStatus`, `GlobalMemoryStatusEx`)를 씁니다. 다른 OS에서는 `ac_online=None`이 되어 멈춥니다 (`fusion.py` 214행, `exp_c.py` 176행) |
| GPU | CUDA 필수, CPU fallback 없음. 실행 전 여유 VRAM BGE 3,000 MiB / Qwen 3,500 MiB, 여유 RAM 4 GiB 이상, **AC 전원** | `ce5.py` `VRAM_NEED_MIB`, `exp_c.py` `preflight_decision` |
| 원래 실행 GPU | NVIDIA GeForce RTX 4070 Laptop GPU 8 GB (capability 8.9) | `f01-report.json` `gpu` |
| Python | 3.12.10 | `f01-report.json` `python` |
| torch | **2.11.0+cu128** (CUDA 12.8) | `f01-report.json` `gpu.torch` |
| sentence-transformers | **5.7.0** | `ai/rag_gold_v2/reference/e0-dev30.json` `measured_with`. 코퍼스 태그 조건(아래) |
| transformers | **5.22.1** | 같은 곳. 코퍼스 태그 조건 |
| huggingface-hub / tokenizers / numpy | 2.4.0 / 0.23.3 / 2.5.4 | 같은 조합을 가진 로컬 venv의 값. **E15~E18 실행 기록에는 없음(참고값)** |
| PostgreSQL / pgvector | 16 / 0.8.7 (`pgvector/pgvector:pg16`) | `ai/rag_step1/README.md` |
| Git 줄바꿈 | 설정 무관 (`ai/rag_gold_v2/.gitattributes`가 고정) | 아래 설명 |

**버전을 정확히 맞춰야 하는 이유 (코퍼스 태그)**
- 저장 청크는 `model_tag`로 찾습니다. 태그는 `EmbeddingSpec` 전체(device, batch, 라이브러리 버전 포함)의 SHA-256 앞 16자리입니다(`ai/rag_step1/embedding.py` 51행).
- 실험이 읽는 태그는 `BAAI/bge-m3@5617a9f6…:a294c9f1611c0820`입니다(`e0-dev30.json` `corpus.model_tag`).
- 이 값은 `device=cuda`, sentence-transformers 5.7.0, transformers 5.22.1, torch 2.11.0+cu128 조합에서만 나옵니다. 2026-11-11에 계산으로 확인했습니다.
  - transformers 5.22.2로 계산하면 `f815a64f…`가 나옵니다.
  - CPU로 계산하면 `dee1435d…`가 나옵니다.
- 버전이 다르면 색인은 성공해도 실험 코드가 그 코퍼스를 찾지 못합니다.

**줄바꿈 조건**
- 실험 코드는 자기 자신과 고정 파일의 SHA-256을 대조합니다(`config.json`의 `code_sha256`). 고정 해시의 기준이 파일마다 다릅니다.
  - `__main__.py`: CRLF 기준
  - 나머지 7개: LF 기준
- `ai/rag_gold_v2/.gitattributes`가 파일별 checkout 줄바꿈을 고정합니다. `core.autocrlf` 설정과 관계없이 해시가 맞습니다.
- 이 파일을 지우거나 고치면 `code differs from the frozen config`로 멈춥니다. 확인 방법:

```powershell
.\.venv\Scripts\python.exe -c "import json,hashlib; c=json.load(open('docs/experiments/rag-1110/e18-final-holdout/config.json',encoding='utf-8'))['code_sha256']; print({f: hashlib.sha256(open(f,'rb').read()).hexdigest()==h for f,h in c.items()})"
# 기대: 8개 모두 True
```

**설치 (새 worktree 루트, PowerShell)**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ai/requirements-rag.txt
.\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install sentence-transformers==5.7.0 transformers==5.22.1
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "import torch, transformers, sentence_transformers as st; print(torch.__version__, torch.cuda.is_available(), transformers.__version__, st.__version__)"
# 기대: 2.11.0+cu128 True 5.22.1 5.7.0
```

## 5. 모델 캐시

- 실행 중에는 `HF_HUB_OFFLINE=1`로 둡니다. 코드가 `local_files_only=True`로 읽기 때문에 **미리 받아 둬야** 합니다.
- `--cache`에는 Hugging Face **hub 형식** 폴더를 줍니다(`<cache>/models--Qwen--Qwen3-Embedding-0.6B/snapshots/<revision>/`).

| 모델 | revision | 고정 확인 |
|---|---|---|
| `BAAI/bge-m3` | `5617a9f61b028005a4858fdac845db406aefb181` | `rag_step1.embedding.PINNED_REVISION` |
| `Qwen/Qwen3-Embedding-0.6B` | `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` | `model.safetensors` `0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd`, `tokenizer.json` `def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a` (`exp_c.verify_model_files`) |

CE(`bge-reranker-v2-m3`)는 f01 실행에 필요 없습니다.

```powershell
$hub = "D:\hf_hub"   # 예시. 원하는 경로
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download as d; d('BAAI/bge-m3', revision='5617a9f61b028005a4858fdac845db406aefb181', cache_dir=r'$hub'); d('Qwen/Qwen3-Embedding-0.6B', revision='97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3', cache_dir=r'$hub')"
```

## 6. 코퍼스(DB) 준비 — 재색인

- 기존 조건은 전용 DB `auditflow_rag_structure`, 청커 `structure-v1-800`(`rag_step1.store.EXPERIMENTS`), 문서 109건, 청크 1,393개입니다.
- **원본 데이터로 다시 만들 수 있습니다.** 원본은 `backend/dummy_data/`의 PDF 109건과 xlsx이고, main에 있습니다. xlsx SHA-256 `4e42ec53…`은 실행 당시와 같습니다.
- 그래서 DB 덤프는 필수가 아닙니다. 재색인 결과가 아래 게이트를 통과하지 못하면 §9의 덤프 경로를 씁니다.
- DB 덤프는 Git에 올리지 않습니다.

**접속 정보 파일** `.env.rag-local`: Git에서 제외됩니다. 값은 직접 정합니다.

```text
RAG_STRUCTURE_DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:55434/auditflow_rag_structure
```

**명령** (`ai/rag_step1/README.md`의 기존 절차 중 structure만)

```powershell
docker run -d --name auditflow-rag-step1 -e POSTGRES_PASSWORD=<임의 비밀번호> -p 127.0.0.1:55434:5432 pgvector/pgvector:pg16
$env:PYTHONPATH = 'ai;backend'
$metadata = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName
.\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local prepare  --experiment structure --url-env RAG_STRUCTURE_DATABASE_URL --metadata $metadata
.\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local index    --experiment structure --url-env RAG_STRUCTURE_DATABASE_URL --revision 5617a9f61b028005a4858fdac845db406aefb181 --device cuda --cache $hub --report storage/rag/structure-first.json
.\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local validate --experiment structure --url-env RAG_STRUCTURE_DATABASE_URL --index-report storage/rag/structure-first.json
```

- `prepare`는 기존 Alembic 마이그레이션과 `scripts.seed_documents`를 그대로 실행합니다. DB 생성과 vector 확장 설치 권한이 필요합니다.
- `index`는 **`--device cuda`와 §4 버전**으로 실행해야 태그가 `…:a294c9f1611c0820`이 됩니다. 보고서의 `embedding_spec`에서 확인하세요.

**재색인 후 달라질 수 있는 것과 그것을 잡는 게이트**

| 항목 | 위험 | 게이트 (완화 금지) |
|---|---|---|
| DB 내부 ID (`document_chunks.id`) | 달라짐 | 영향 없음. 청크 순서는 `ORDER BY doc_key, chunk_index`(`rag_step2/corpus.py` 89행). 문서 ID는 seed의 uuid5 고정 네임스페이스로 만듦 |
| 청크 텍스트·순서 | Parser·Chunker가 바뀌면 달라짐 | f01이 `C1-vectors.meta.json`의 `input_fingerprint` = `b45693100469da8eb3c92b3ebb4d04d20ec01a7ed0b919cbf5fc43a1acad5e8e`(doc_key·chunk_index·index_text 해시)와 대조 |
| 문서 버전·해시 | xlsx·PDF가 바뀌면 달라짐 | `doc_versions_sha256` = `84a7c57ce3869a1d47f15892c3cf36e0f1df80d3dd1596f38df39c45736441f2` 대조 |
| 모델 태그 | 라이브러리 버전·device가 다르면 달라짐 | 실험 코드가 해당 태그로만 코퍼스를 읽음. `rag_service.compat` 확인 |
| **BGE-M3 저장 벡터** | GPU·드라이버가 다르면 부동소수점이 미세하게 달라질 수 있음 | f01이 F0·R2(BGE 사용) 순위를 E16 저장 순위와 **완전 일치**로 대조. 근소한 동점 문항에서 순위가 바뀌면 실패할 수 있음 |
| Qwen 질의 벡터 | 질의는 실행 시 GPU에서 인코딩되므로 위와 같은 위험 | F1·R1 순위 == E16 저장 순위 |

## 7. B4(0.6B) 재현 실행

**준비물**
- `C1-vectors.npy`(Qwen 0.6B 코퍼스 벡터): Git에 없습니다. 별도로 받습니다(§9). f01은 이 파일의 SHA-256을 고정 대조하므로 직접 다시 임베딩한 파일로는 실행되지 않습니다.
- 나머지는 이 폴더에 있습니다.

```powershell
$env:PYTHONPATH = 'ai;backend'; $env:HF_HUB_OFFLINE = '1'
$X = 'docs/experiments/rag-1110'
New-Item -ItemType Directory -Force storage/rag/exp-c | Out-Null
Copy-Item "$X/e15-exp-c/C1-vectors.meta.json" storage/rag/exp-c/
# 별도로 받은 C1-vectors.npy 를 storage/rag/exp-c/ 에 두고 해시 확인:
(Get-FileHash storage/rag/exp-c/C1-vectors.npy -Algorithm SHA256).Hash   # 53AD2C433CE1B0970ABD762EDB7D2991986E7B0C00D6F86319D92C9B0BFC25A8

.\.venv\Scripts\python.exe -m rag_gold_v2.f01 run `
  --config "$X/e17-exp-f01/config.json" --sha256 fcef39c0561dac54cec4b3764cc99494effa6def1122cb35603cc6baf740014a `
  --env-file .env.rag-local --gold "backend/dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --cache $hub `
  --challenge "$X/inputs/challenge_set_approved_v1.0.csv" --ce5-report "$X/e16-exp-ce5/ce5-report.json" `
  --expc-dir storage/rag/exp-c --out storage/rag/exp-f01-repro
```

- `--out`은 새 폴더를 씁니다. 코드는 기존 리포트를 덮어쓰지 않습니다.
- `freeze`는 실행하지 않습니다. 기록된 `config.json`을 그대로 씁니다.

**코드가 실행 중 하는 검사** (하나라도 실패하면 결과 없이 멈추고 `f01-gate-failed.json`을 남김)
1. config 해시 확인, `frozen_config()` == config 확인, 고정 코드 해시 확인
2. 입력 해시 확인: `ce5-report.json`, `C1-vectors.npy`, Challenge CSV. Gold xlsx는 E0 reference와 대조
3. Qwen 모델 파일 해시 확인
4. C1 벡터 메타 확인: 코퍼스 fingerprint, shape (1393, 1024), L2 norm 1 ± 1e-3
5. **4개 평가군(F0·F1·R1·R2) × Dev30·Challenge × Scope OFF/ON의 전체 문서 순위 == E16 저장 순위**: 344건 비교, 기록값 `gate.compared: 344`

**재현 성공 판정**
- 실행이 끝나고 `f01-report.json`에 `"gate": {"reproduced_e16": true, "compared": 344}`가 기록되면 성공입니다. 이 게이트는 Top5보다 엄격한 **전체 순위 일치**를 봅니다.
- 추가로 Dev30 B4(F1) Top5 문서 ID와 순위가 `dev30-b4-top5.json`과 같아야 합니다.

```powershell
.\.venv\Scripts\python.exe -c "import json; a=json.load(open('storage/rag/exp-f01-repro/f01-report.json',encoding='utf-8')); b=json.load(open('docs/experiments/rag-1110/dev30-b4-top5.json',encoding='utf-8')); d=[(q,s) for q in b['per_query'] for s in ('off','on') if a['per_query']['dev30'][q][s]['F1']['ranking'][:5]!=b['per_query'][q][s]['top5']]; print('mismatch', len(d), d[:10])"
# 기대: mismatch 0 []
```

- 기대 지표(기존 실측, E17 `f01-report.json` `summary.dev30.<scope>.metrics.F1`):
  - OFF: Recall@5 1.0, MRR@5 0.9667, nDCG@5 0.9671, HN@5 합계 19
  - ON: Recall@5 1.0, MRR@5 0.9667, nDCG@5 0.9693, HN@5 합계 14

## 8. 재현 조건 상세 (Qwen3-Embedding-0.6B, B4)

| 항목 | 값 | 코드 위치 |
|---|---|---|
| 모델 / revision | `Qwen/Qwen3-Embedding-0.6B` @ `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` | `exp_c.py` 50–53행 |
| Query instruction | 모델 카드 기본 prompt `"query"` = `"Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"`. 로드 시 일치 확인 | `exp_c.py` 54, 237행 |
| 문서 prompt | 없음 (`""`), 입력 = `chunk.index_text` | `exp_c.py` 55행 |
| Pooling | last token (`1_Pooling`, include_prompt), 로드 시 확인 | `exp_c.py` 56, 241–243행 |
| Padding | tokenizer `padding_side="left"`, 로드 시 확인 | `exp_c.py` 232, 239행 |
| L2 정규화 | `normalize_embeddings=True` + 모델 Normalize 모듈. 저장 벡터 norm 1 ± 1e-3 검사 | `exp_c.py` 253, 258, 95–104행 |
| dtype | float32 (로드 dtype 확인). 저장도 float32 | `exp_c.py` 228–236행 |
| batch size | 문서 8, 질의 1건씩 | `exp_c.py` 58, 251–259행 |
| 최대 길이 | 8,192 토큰. 넘으면 자르지 않고 멈춤 | `exp_c.py` 57, 245–249행 |
| 차원 | 1,024 | `exp_c.py` 59행 |
| 코퍼스 벡터 | `C1-vectors.npy` shape (1393, 1024), 파일 SHA-256 `53ad2c43…bfc25a8`, 벡터 SHA-256 `a9acfc9e…26b19e9`, 패딩 probe 최소 cosine 1.0 | `e15-exp-c/C1-vectors.meta.json` |
| Retrieval | BM25 k1=1.2·b=0.75, retriever별 Top50 청크, Scope mask 우선, 문서는 첫 등장 기준 | `e18-final-holdout/config.json` `fixed` |
| DBSF | 후보 집합 C에서 retriever별 정규화 `(x − (μ−3σ)) / 6σ` (모집단 σ), 한쪽 목록에 없으면 실제 점수 보간, clipping 없음, `F = 0.5·n_dense + 0.5·n_bm25` | `fusion.py` 80–97, 99–117행 (E13 B3) |

**HN@5 정의**
- 위치: `ai/rag_gold_v2/__main__.py` `query_metrics`, 187행.
- 정의: `hn_all@5 = |set(ranking[:5]) ∩ HN|`. 질문별로 Top5 문서 중 Hard Negative 문서 수입니다.
- HN 목록:
  - Dev30: Gold xlsx `Gold Set` 시트의 dev 행 `hard_negative_doc_ids` (`dev_hard_negatives`, 157–173행)
  - Challenge: CSV의 `hard_negative_doc_ids` (`challenge_eval.load_challenge`)
  - Scope OFF와 ON에서 같은 HN 목록을 씁니다.
- 리포트의 `hn_all@5_total`은 질문별 값을 더한 값입니다.
- 쌍 비교에서는 HN이 줄면 개선으로 셉니다(`fusion.py` `HIGHER_IS_BETTER`).
- 보조 지표 `hn_above_first_relevant`(`fusion.py` 162행): Top5에서 첫 정답보다 위에 있는 HN 수.

**입력 데이터 SHA-256**

| 입력 | SHA-256 |
|---|---|
| `backend/dummy_data/AuditFlow_AI_문서더미_109건.xlsx` | `4e42ec53aebf060dcc949eac01e9fb1e622c51c74ba9abfb6d416cb68785d9e1` |
| `inputs/challenge_set_approved_v1.0.csv` | `5094c01124070474846e77d0db9b7863f28cd3ca8c98dd89dfde84d61e4bec01` |
| `e16-exp-ce5/ce5-report.json` | `5aab5163ec808f5ac98512195353ebe5e5d19e5ac62aa861bb8d3c60c493a449` |
| `e16-exp-ce5/config.json` | `f497385de79a26d37ede104ecbcfc1c239c75cee9dd37275f76e31dd2a71e056` |
| `e17-exp-f01/config.json` | `fcef39c0561dac54cec4b3764cc99494effa6def1122cb35603cc6baf740014a` |
| `C1-vectors.npy` (Git 미포함) | `53ad2c433ce1b0970abd762edb7d2991986e7b0c00d6f86319d92c9b0bfc25a8` |
| `e17-exp-f01/f01-report.json` | `e9e9886293d812e0b2795009f12137c845f6d5b498b615b43a07b288315c5c6b` |
| `e18-final-holdout/final-report.json` | `472ccf9455ebe330118cf8232816bd6aaa99830cc85098d556cfc776f0b64ef5` |

## 9. Git에 포함하지 않은 파일

| 파일 | 크기 | 필요 여부 | 전달 방법 |
|---|---|---|---|
| `C1-vectors.npy` (E15 Qwen 0.6B fp32 코퍼스 벡터) | 5,705,856 B | **f01 실행에 필수** | 팀 공유 드라이브 등 Git 밖으로 받고 SHA-256 확인 |
| `C1h-vectors.npy` (fp16) | 5,705,856 B | 불필요 | — |
| DB 덤프 (`auditflow_rag_structure`) | — | 재색인이 §6 게이트를 통과하면 불필요 | 실패 시에만 `pg_dump`로 Git 밖에서 전달 |
| `.env.rag-local` | — | 필요하지만 각자 작성 | 공유하지 않음 |
| HF 모델 가중치 | — | 필요 | §5 명령으로 직접 받음 |
| E13 `fusion-report.json`, E14 `challenge-report.json`, E1 리포트 | 2.1 MB 등 | f01에는 불필요 (E15·E16 재실행 때만 필요) | 필요하면 요청 |
| 시각화 그림·`verification.json`·`VISUALIZATION-ANALYSIS.md` | — | 불필요 | 로컬 절대경로가 들어 있어 제외 |
| 각 실험 `run.log` (E16·E17·E18) | 6–17 KB | 불필요 (모델 로딩 진행 표시와 요약 출력) | 저장소 `.gitignore`의 `*.log` 규칙 때문에 제외. 요약 값은 각 리포트 JSON에 있음 |

## 10. 4B 실험으로 넘어갈 때

이 브랜치에는 4B 코드가 없습니다. 아래는 기존 재현 조건을 지키기 위한 주의사항입니다.

- 고정 파일(`exp_c.py`, `fusion.py`, `challenge_eval.py`, `__main__.py`, `ce5.py`, `cerrf.py`, `f01.py`)은 바꾸지 않습니다.
  해시가 고정되어 있어서 한 줄만 바뀌어도 기존 재현이 멈춥니다. 4B는 새 파일과 새 config로 만듭니다.
- 비교는 Dev30·Challenge13에서 B0와 B4(0.6B) 기준으로 합니다. Holdout18은 쓰지 않습니다.
- 4B는 VRAM 요구량이 0.6B보다 큽니다. 0.6B용 `VRAM_NEED_MIB` 3,500 MiB 기준은 그대로 쓸 수 없습니다(미측정).

## 11. 남은 위험

1. **BGE·Qwen 벡터의 GPU 간 미세 차이:** 다른 GPU에서 F0·R2(BGE), F1·R1(Qwen 질의)의 완전 순위 게이트가 실패할 수 있습니다. 실패하면 게이트를 완화하지 않고 `f01-gate-failed.json`을 공유합니다. 필요하면 DB 덤프로 BGE 벡터를 맞춥니다.
2. **라이브러리 버전:** §4 버전이 아니면 코퍼스 태그가 달라져 코퍼스를 읽지 못합니다. E15~E18 실행 시 transformers·sentence-transformers 버전은 리포트에 기록되지 않았습니다. 2026-11-09 E0 reference 기록과 코퍼스 태그 계산으로만 확인했습니다.
3. **Windows 전용 preflight:** Linux·macOS에서는 실행 전에 멈춥니다.
4. **Challenge CSV 원본 위치:** 원본 `ai/rag_challenge_set/`는 아직 main에 없는 별도 작업입니다. 이 폴더의 사본은 해시가 같은 입력 사본입니다.
5. **이 재현은 독립 검증이 아닙니다:** 같은 개발 셋(Dev30·Challenge13)에서 기존 결과를 다시 만드는 것입니다.
