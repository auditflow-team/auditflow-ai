# Advanced RAG STEP 1 — 평가 기반과 임베딩 적재

기준 커밋: `origin/main` `97c110b`. Parser #25와 Chunker #34를 재사용합니다.
DB 모델·마이그레이션·공통 contracts를 수정하지 않습니다. 이 모듈은 오프라인 실험용이며 검색 API가 아닙니다.

## 구성

| 파일 | 역할 |
|---|---|
| `gold.py` | XLSX Gold Set에서 dev만 반환, split 수·정답 문서 ID 검증 |
| `metrics.py` | 문서 단위 binary Recall@5, MRR@5, nDCG@5와 무정답 질의 별도 집계 |
| `embedding.py` | BGE-M3 실제 추론, 불변 리비전·설정 태그, 차원·유한값·0벡터·토큰 길이 검증 |
| `store.py` | 기존 `document_chunks`에 문서 단위 원자적 적재, 재실행·동시 실행·해시 가드 |
| `pipeline.py` | 기존 Parser → Chunk.index_text → 임베딩 → DB, 실패 보고서·시간·RSS 측정 |
| `local_db.py` | 명시적인 전용 DB 초기화: 기존 Alembic revisions 및 공식 seed CLI 실행 |
| `__main__.py` | prepare / index / validate / gold-info / evaluate-dev |

## 실험 분리와 DB 안전 조건

기존 UNIQUE 키는 `(document_id, document_sha256, chunk_index)`라 청커 종류를 구분하지 않습니다.
따라서 기존 테이블에 실험 구분을 억지로 끼워 넣지 않고 **전용 DB 두 개**에서 같은 스키마를 사용합니다.

- Structure-aware: `auditflow_rag_structure`, `structure-v1-800`.
- Fixed-size: `auditflow_rag_fixed`, `fixed-v1-500`.
- DB 테스트: `auditflow_rag_test_structure` / `auditflow_rag_test_fixed`만 허용합니다.
- URL의 DB 이름을 연결 전에 검사하고, 연결 후 실제 `current_database()`, `VECTOR(1024)` 및 청커 버전을 검사합니다. 운영 DB나 다른 실험 DB에는 접속/적재하지 않습니다.
- 색인 경로는 `documents`의 ID·doc_key·version·sha256만 직접 읽습니다. 문서 시드는 기존 제공 인터페이스를 사용합니다. 페이지·제품·Lot 등을 별도 임의 컬럼에 복제하지 않습니다.
- 임베딩은 트랜잭션 밖에서 계산합니다. 저장 시 advisory lock과 문서 행 `FOR UPDATE`를 획득하고 SHA를 다시 확인합니다. 문서의 이전 청크 삭제와 새 청크 삽입을 같은 트랜잭션에서 실행합니다.
- 동일 문서·원문/색인 텍스트·모델 설정·청커·페이지·절 경로가 모두 같으면 추론/쓰기 없이 건너뜁니다. 설정이나 원문이 달라지면 전체 문서를 교체하므로 청크 수 감소 시에도 남는 행이 없습니다.
- `current_rows(model_tag)`는 `documents.sha256 = document_chunks.document_sha256`, 모델 태그, 실험 버전을 모두 확인합니다. 향후 검색도 이 조건을 재사용해야 합니다. 해시가 변경된 문서는 재색인 전까지 결과에서 제외됩니다.
- PDF 바이트와 `documents.sha256`이 다르면 임의로 문서 테이블을 갱신하지 않고 중단합니다. 기존 문서 시드/문서 관리 인터페이스로 해시를 갱신한 뒤 재시도합니다.
- 실패 시 해당 문서 쓰기는 롤백되며 이전에 완료된 문서는 유지됩니다. 같은 명령을 재실행하면 완료된 문서는 건너뛰고 미완료 문서부터 처리합니다. JSON 보고서는 원자적으로 교체되며 비밀 URL을 포함하지 않습니다.

## Gold 평가와 누출 방지

- 현재 시트: **Gold Set v2** (PR #99, 감사관 문서 요청형 48문항) — dev 30건, holdout 18건. 로더는 분할 개수와 전역 query_id 중복을 확인하고 **dev 30건만 반환**합니다. holdout 질의·정답은 반환/평가하지 않습니다. 워크북의 `RAG검증연결` 시트는 평가에 쓰지 않습니다.
- 문서 정답은 `relevant_doc_ids`의 `DOC-xxx | DOC-yyy` 목록으로 읽으며 binary relevance로 취급합니다. 적격성·공개 승인 판단으로 사용하지 않습니다.
- 정답 문서가 빈 질의는 Recall/MRR/nDCG의 평균에서 제외하고 개수·빈 결과 비율·오답 반환 수를 별도로 집계합니다. 현재 dev에는 빈 정답 질의가 0건이며 단위 테스트가 해당 경로를 검증합니다.
- 순위는 문서 단위입니다. 중복 문서(여러 청크)는 처음 등장한 한 번만 계산한 뒤 상위 5문서를 사용합니다. Recall의 분모는 전체 정답 문서 수입니다. MRR은 최초 정답 순위의 역수, nDCG는 `1/log2(rank+1)`의 DCG를 상위 `min(5, 정답 수)`개의 이상 순위 DCG로 나눕니다.
- dev의 모든 query_id가 예측 JSON에 있어야 합니다. 결과 없음은 `[]`로 명시합니다. 누락·알 수 없는 질의·holdout 평가는 거부합니다.
- 색인 경로는 `gold.py`를 import하지 않고 XLSX를 열지 않습니다. 입력은 DB 문서 식별 정보와 PDF, 모델에는 오직 `Chunk.index_text`만 전달됩니다. 질문·정답·hard negative·기대 응답 경로·평가 라벨을 색인하지 않습니다. 테스트가 workbook 접근을 차단한 상태에서 실제 DB 적재를 검증합니다.
- 이 모듈은 검색 성능을 재지 않습니다. 검색 평가 기준선은 Gold v2 Dev30 **E0**([rag_gold_v2/README.md](../rag_gold_v2/README.md))이며, 이 로더·지표를 그대로 씁니다. holdout은 평가하지 않습니다.

## 모델과 실행 설정

- 모델: [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3), dense output.
- 실행 리비전: `5617a9f61b028005a4858fdac845db406aefb181`.
  `embedding.PINNED_REVISION`이며 `index --revision`과 `BgeM3()`의 기본값입니다. 생략해도 이 리비전을 씁니다.
  다른 값을 명시하면 기존처럼 40자리 SHA는 그대로, 브랜치·태그는 실행 시점의 SHA로 해석해 태그·보고서에 기록합니다.
- 실제 probe 및 2,724개 적재 벡터 모두 **1024차원, 유한값**을 확인했습니다. 차원 축소나 가짜 벡터 대체는 없습니다.
- float32, L2 정규화, batch=8, max_tokens=8192, CUDA. 토큰 한도를 넘으면 조용히 잘라 넣지 않고 실패합니다. 빈 index_text와 0벡터도 거부합니다.
- `sentence-transformers 5.7.0`, `transformers 5.22.1`, `torch 2.11.0+cu128`, Python 3.12.10.
- `embedding_model`: `BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181:a294c9f1611c0820`.
- 태그에는 모델 SHA와 설정/라이브러리 버전의 SHA-256 축약값을 넣고, 전체 설정은 각 실행 JSON의 `embedding_spec`에 기록합니다. JSON은 실행 증빙으로 보관해야 하며 태그만으로 설정 원문을 복원할 수는 없습니다.
- [SentenceTransformer encode API](https://sbert.net/docs/package_reference/sentence_transformer/model.html)와 [pgvector Python 공식 문서](https://github.com/pgvector/pgvector-python)를 사용합니다.

## 재현 (새 worktree 루트, PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ai/requirements-rag.txt
# CUDA GPU를 사용할 때: 공식 PyTorch CUDA 빌드를 별도 설치합니다.
# 이번 환경에서 실행한 명령:
.\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps torch --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip check
$env:PYTHONPATH = 'ai;backend'
```

PostgreSQL/pgvector 서버가 필요합니다. 이번 검증에서는 운영 컨테이너와 분리된 새 컨테이너
`auditflow-rag-step1` (`pgvector/pgvector:pg16`, `127.0.0.1:55434`)를 사용했습니다.
실행 후에도 두 실험 DB와 테스트 DB를 남겼습니다. 컨테이너를 삭제하면 그 안의 데이터는 사라집니다.
별도 지속 볼륨/백업은 필요한 환경에서 준비하세요.

접속 URL은 환경변수로 전달합니다. 이번 실행에서 무작위 로컬 자격증명은 Git 제외 파일
`.env.rag-local`에만 저장했습니다. 코드나 보고서에는 비밀값이 없습니다.
새 환경에서는 다음 **이름**으로 실제 접속 URL을 직접 설정하세요:

```text
RAG_STRUCTURE_DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:<port>/auditflow_rag_structure
RAG_FIXED_DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:<port>/auditflow_rag_fixed
RAG_TEST_STRUCTURE_DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:<port>/auditflow_rag_test_structure
```

`--env-file`은 명시적으로 선택한 파일만 읽으며 다른 worktree의 `.env`를 자동으로 읽지 않습니다.
환경변수를 이미 설정했다면 아래 명령에서 `--env-file .env.rag-local`을 빼면 됩니다.
`prepare`에는 전용 DB 생성·vector 확장 설치 권한이 필요합니다. 기존 마이그레이션을 그대로 실행하며,
Windows에서 한글 INI를 cp949로 읽는 Alembic 오류는 programmatic Config로 피합니다.

```powershell
$metadata = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName
foreach ($experiment in @('structure','fixed')) {
  $urlEnv = 'RAG_' + $experiment.ToUpper() + '_DATABASE_URL'
  .\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local prepare --experiment $experiment --url-env $urlEnv --metadata $metadata
  .\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local index --experiment $experiment --url-env $urlEnv --revision 5617a9f61b028005a4858fdac845db406aefb181 --report "storage/rag/$experiment-first.json"
  .\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local validate --experiment $experiment --url-env $urlEnv --index-report "storage/rag/$experiment-first.json"
}
.\.venv\Scripts\python.exe -m rag_step1 gold-info --gold $metadata
# 검색기가 만든 문서 순위 JSON 예: {"G001":["DOC-021"], ...dev 30건 모두...}
.\.venv\Scripts\python.exe -m rag_step1 evaluate-dev --gold $metadata --predictions storage/dev-predictions.json --report storage/dev-metrics.json
```

두 번째 index 실행은 보고서 이름을 `*-rerun.json`으로 바꾸세요. 모델의 실제 차원 검사용 probe는
실행되지만, 완료된 문서의 임베딩은 재계산하지 않습니다. 모델 캐시는 `hf_cache/`, 보고서는 `storage/`에 두며 둘 다 Git에서 제외됩니다.

## 실제 검증 결과 (2026-11-05)

Windows 11, RTX 4070 Laptop GPU 8GB, PostgreSQL 16/pgvector 0.8.7.
기존 Alembic head `d61b69ce8029`를 두 DB에 적용했습니다.

| 항목 | Structure-aware DB | Fixed-size DB |
|---|---:|---:|
| PDF / 페이지 | 109 / 451 | 109 / 451 |
| 청크·임베딩 행 | 1,393 | 1,331 |
| 모델 태그 종류 | 1 | 1 |
| 실제 차원 / 유한값 | 1024 / 모두 정상 | 1024 / 모두 정상 |
| 중복 UNIQUE 키 / 오래된 해시 행 / 순서 이상 문서 | 0 / 0 / 0 | 0 / 0 / 0 |
| 재실행 새로 쓴 문서 / 건너뛴 문서 | 0 / 109 | 0 / 109 |
| 최초 파싱+청킹+추론+DB 적재 시간 (초) | 32.8877 | 27.4838 |
| 위 구간 최대 RSS (GiB, 50ms 샘플) | 3.206 | 1.616 |
| 모델 로드+probe 시간 (초, 별도 구간) | 39.7138 | 12.4157 |
| 모델 로드 구간 최대 RSS (GiB) | 3.531 | 3.108 |
| 재실행 파싱+동일성 확인 시간 (초, 모델 로드 제외) | 4.0965 | 4.0823 |

벡터 L2 norm 제곱 범위는 structure `0.9999997616–1.0000002384`, fixed
`0.9999997616–1.0000003576`이었습니다. Fixed 최초 추론 구간의 CUDA peak allocated는
2,390,247,936 bytes였습니다. Structure 최초 실행은 GPU peak 계측을 추가하기 전이라 해당 값은 미측정입니다.
모델 다운로드 시간·PostgreSQL 프로세스 메모리는 위 측정에서 제외합니다. 캐시/백그라운드 회귀 테스트 조건이
같지 않으므로 이 시간을 엄밀한 청커 속도 비교나 검색 성능 지표로 해석하지 않습니다.

원시 실행 증빙: `storage/rag/structure-first.json`, `fixed-first.json`, `structure-rerun.json`,
`fixed-rerun.json`, `db-audit.json` (로컬, Git 제외).

2026-11-06 읽기 전용 재확인 (`default_transaction_read_only=on` 세션, SELECT만): 두 실험 DB 모두 Alembic `d61b69ce8029`,
문서 109건 전부 청크 보유, 청크 1,393 / 1,331행이 보고서와 일치, `embedding_model` 1종(위 고정 리비전 태그),
청커 버전 1종, `documents.sha256` 불일치·고아 행·UNIQUE 중복·순서 이상·빈 text 0건, 차원 1024만 존재,
L2 norm 0.99999993–1.0000001.

테스트 전 test DB를 동일한 prepare 명령으로 준비하고 URL 변수를 설정합니다.

```powershell
.\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local prepare --experiment structure --url-env RAG_TEST_STRUCTURE_DATABASE_URL --metadata $metadata
.\.venv\Scripts\python.exe -c "from rag_step1.__main__ import load_environment; from pathlib import Path; load_environment(Path('.env.rag-local')); import pytest; raise SystemExit(pytest.main(['ai/tests','-q','-p','no:cacheprovider']))"
.\.venv\Scripts\python.exe -m pytest tests/backend/rules/test_context_checker.py -q -p no:cacheprovider
```

최종 결과 (2026-11-06, 같은 컨테이너, test DB `auditflow_rag_test_structure`, 브랜치 기준 `97c110b` + 리비전 고정 변경):
AI 전체 **93 passed, 0 skipped, 0 failed** (기존 56개 포함, 실제 DB 테스트 6개 포함), Context Checker **22 passed**.
`RAG_TEST_STRUCTURE_DATABASE_URL` 없이 실행하면 DB 테스트 6개가 skip되고 87 passed, 6 skipped입니다.
두 테스트 묶음은 기존 conftest 이름 충돌을 피하려고 별도 프로세스로 실행합니다.
DB 테스트는 실제 PostgreSQL에서 왕복·중복·동시 쓰기·해시 변경·설정 변경·잘못된 벡터 거부·
삽입 후 PostgreSQL 오류(division by zero) 롤백과 재시도, 저장된 `text`의 원문 보존을 검사합니다.
테스트 전후 test DB의 `documents`·`document_chunks` 행 수는 같았습니다 (109 / 0).
테스트 더블 임베딩은 단위/장애 테스트에만 쓰며 위 2,724개 벡터는 실제 BGE-M3 출력입니다.

## 현재 상태와 한계

- 이 모듈이 만든 structure 코퍼스(`auditflow_rag_structure`, 태그 `…:a294c9f1611c0820`)가 Gold v2 E0 기준선의 코퍼스입니다.
  E0는 이 DB를 읽기만 하며 재색인하지 않습니다. 팀원이 같은 코퍼스를 쓰는 방법과 제약은
  [rag_gold_v2/README.md](../rag_gold_v2/README.md#3-재현-제약)를 참고하세요.
- 검색 엔진은 `rag_step2`, 검색 API는 `rag_service`·`backend/app/search`에 있습니다. holdout 평가는 실행하지 않았습니다.
- 운영 DB 이관이나 한 DB 안에서 실험을 동시에 관리하는 영구 스키마가 필요하면 DB 담당자와 별도 합의해야 합니다.
