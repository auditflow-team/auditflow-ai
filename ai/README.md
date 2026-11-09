# ai/ — 파싱·검색 (담당: 최윤지)

## 검색 평가 기준선 — Gold Set v2 E0 (`rag_gold_v2`)

팀 공통 검색 평가 기준은 **Gold Set v2 Dev30 E0** 입니다 ([ADR-012](../docs/architecture-decisions.md#adr-012-gold-set-v2-e0를-검색-평가-공통-기준선으로-사용)).
설정·기준 결과·팀원 재현 절차(`freeze` → `run` → `verify`)는 [rag_gold_v2/README.md](rag_gold_v2/README.md),
질문별 기준 Top 10과 지표는 [rag_gold_v2/reference/e0-dev30.json](rag_gold_v2/reference/e0-dev30.json)에 있습니다.
Holdout 18문항과 워크북 `RAG검증연결` 시트는 평가에 쓰지 않습니다. 검색 구성을 바꾸는 실험은 이 기준선과 같은 조건으로 비교합니다.

Gold Set v1 시기의 실험(STEP 2 E1/E2, E3 청킹 실패 분석, E4 Contextual Indexing, X 시리즈) 수치는 Gold·임베딩 환경이 달라
v2 결과와 직접 비교하지 않습니다. E3·E4 실험 코드는 main에서 정리했고 Git 이력과 백업 브랜치 `backup/rag-work-20261108`에 남아 있습니다.

## 임베딩 적재 (`rag_step1`)

PDF → 청커 → BGE-M3 → 실험 전용 pgvector DB 적재, Gold dev 로더(`gold.py`)와 문서 단위 지표(`metrics.py`)는
[rag_step1/README.md](rag_step1/README.md)를 참고하세요. 운영 DB, 기존 마이그레이션, 공통 계약은 변경하지 않습니다.

## 검색 엔진 (`rag_step2`)

BM25 · Dense · RRF 검색기(`retriever.py`·`ranking.py`·`tokenizer.py`·`scope.py`·`corpus.py`)는 검색 서비스와 E0가 함께 씁니다.
[rag_step2/README.md](rag_step2/README.md) 참고. `experiments.py`(STEP 2 E1/E2 러너)는 HTTP E2E(`infra/e2e/search_http_e2e.py`)의
오프라인 기대값 형식 때문에 유지합니다.

## 검색 서비스 (`rag_service`) — contracts §5-A

검색 API(`backend/app/search/service.py`)가 쓰는 운영 코퍼스 읽기 전용 로더(`corpus.py`)와 문서 Top-k 조립(`hits.py`)입니다. 순위는 Gold v2 E0 기준선과 같은 `hybrid_doc`(N=50, RRF k=60)를 그대로 씁니다.

- **ACL 적용:** 검색 ACL(`app.governance.acl.search_allowed_document_ids`, 신예림)이 돌려준 허용 문서 집합을 BM25·Dense **후보 선택 전에** 마스크로 겁니다. 비인가 문서는 순위·RRF 융합·Top-k에 들어가지 않습니다. `validate_hits`가 응답마다 다시 확인합니다.
- **런타임 미연결:** 운영 DB `document_chunks` 적재, BGE-M3 질의 인코더, 페이지 원문 출처가 아직 연결되지 않아 검색 API는 503 `SEARCH_NOT_CONFIGURED`를 냅니다.
- **질의 인코더 (`encoder.py`):** `QueryEncoder` 인터페이스와 CPU용 `BgeM3QueryEncoder`(고정 revision `PINNED_REVISION`, 출력 형태·유한값·정규화 확인, 실패하면 `EncoderError`). 테스트 전용 `fake_encoder.py`(**FAKE**, 검색에 쓰지 않음).
- **호환성 검사 (`compat.py`):** 저장된 GPU 임베딩을 CPU 인코더로 재사용해도 되는지 판정합니다 (근거: [CPU 호환성 실험](rag_cpu_compat/README.md), PR #73).
  - 코퍼스는 **저장된 태그**와 `chunker_version`으로 지정합니다 (`CorpusConfig`, 환경변수 `SEARCH_CORPUS_MODEL_TAG`·`SEARCH_CORPUS_CHUNKER_VERSION`). 태그는 검토된 등록표 `KNOWN_CORPORA`에 있어야 하며, 등록표의 spec이 그 태그를 다시 만들어내는지 import할 때 확인합니다. `model_tag` 생성 규칙은 바꾸지 않았습니다.
  - 모델 필드(model_id, revision, dimension, normalize, dtype, max_tokens)만 비교하고, 실행 환경 값(device, batch_size, 라이브러리 빌드)만 다른 것은 실패로 보지 않습니다.
  - 저장된 청크 8개(고르게 분산, 결정적)의 `index_text`를 다시 임베딩해 모두 cosine ≥ **0.9999(후보 기준, 채택 전)** 이어야 하고, `encode_query` 경로도 같은 값을 내야 합니다.
  - 설정 누락·모르는 코퍼스·코퍼스 불일치·모델 불일치·인코더 오류·probe 실패는 모두 `EncoderIncompatible(reason)`으로 막습니다 (fail-closed). 검색 런타임 연결은 다음 STEP입니다.
- ML 런타임 결정 초안: [rag_service/ADR-011-draft.md](rag_service/ADR-011-draft.md) (팀 합의 후 `docs/architecture-decisions.md`로 옮김)

### 개선 과제 — BM25 통계의 비인가 문서 영향 (미착수, 2026-11-06 기록)

| 항목 | 내용 |
|---|---|
| 현상 | `Bm25Index`의 IDF(`df`)와 평균 문서 길이는 **전체 코퍼스**(비인가 문서 포함)로 한 번 계산합니다. ACL 마스크는 후보 선택에만 적용됩니다 |
| 영향 | 허용 문서끼리의 BM25 점수 → 순서가 비인가 문서의 단어 분포에 따라 조금 달라질 수 있습니다. 같은 질의를 반복해 순서 변화를 관찰하면, 이론상 비인가 문서에 어떤 단어가 많은지 아주 약하게 추측할 수 있습니다 |
| 영향 없음 | 비인가 문서의 ID·제목·본문·청크·점수는 응답과 `SEARCH_EXECUTED` 기록에 나오지 않습니다. Dense 점수는 문서별 독립이라 해당 없습니다. 응답 `relevance_score`는 RRF(순위 기반) 값입니다 |
| 개선 후보 | ① 요청마다 허용 문서만으로 BM25 통계를 다시 계산 ② 허용 범위(권한 표 등급 조합)별 BM25 색인을 미리 만들어 캐시 ③ 현 상태 유지(위험 수용, 팀 합의) |
| 확인할 것 | 후보 ①·②는 순위 결과가 달라질 수 있어 Gold v2 Dev30 E0 기준선 대비 재평가(`python -m rag_gold_v2 verify`로 차이 확인)가 필요합니다. 실제 사용자 권한 정책(TBD)이 정해진 뒤 범위 조합 수를 보고 결정합니다 |
| 이번 상태 | 검색 알고리즘은 바꾸지 않았습니다 (PR #55) |

## BGE-M3 CPU 호환성 실험 (`rag_cpu_compat`)

저장된 GPU 임베딩을 CPU 질의 임베딩으로 검색할 수 있는지 확인한 오프라인 실험입니다. 결과·재현 방법은 [rag_cpu_compat/README.md](rag_cpu_compat/README.md)를 참고하세요.
결론(2026-11-06 승인): 기존 GPU 임베딩 재사용, CPU 재색인 안 함. 호환성 검사는 `rag_service/compat.py`로 구현했고 E0도 이 검사를 씁니다.
이 실험의 벡터 cosine 근거는 Gold와 무관하게 유효하며, 함께 기록된 검색 지표 비교는 Gold v1 dev 기준입니다.

## PDF 파서 (`pdf_parser`) — contracts §5-F

PDF를 페이지별 원문 텍스트로 미리 파싱해 저장하고, `get_document_pages(ref)`로 돌려줍니다.

```python
from pdf_parser import JsonDirPageStore, PdfPageService

service = PdfPageService(JsonDirPageStore("storage/parsed_pages"))   # 저장 위치는 커밋되지 않는 경로
service.parse_document(pdf_path, document_id, version)              # 미리 파싱 (해시는 실제 파일로 계산)
pages = service.get_document_pages(ref)                             # list[ParsedPage], page 1부터 오름차순

# Context Checker 연결 (backend/app/governance/evidence.py)
submit_evidence(..., page_source=service.get_document_pages)
```

| 조건 (§5-F) | 구현 |
|---|---|
| 원문만, 요약·LLM 가공 없음 | PyMuPDF `page.get_text("text", sort=True)` 결과를 그대로 저장 |
| 표 안 텍스트 포함 | 위 추출에 포함됨. 표 한 행이 한 줄로 남음 |
| page 1부터 오름차순 | 빈 페이지도 빈 문자열로 남김 |
| 실제 파일 해시 ≠ `ref.sha256` | `DocumentHashMismatchError` |
| 아직 파싱 전 (또는 파일이 바뀐 뒤 다시 파싱 전) | `DocumentNotParsedError` |
| 그 밖의 오류 | `DocumentVersionMismatchError`, `DocumentFileNotFoundError`, `PdfParseError` (모두 `ParserError`) |

- **저장소는 임시입니다.** 최종 저장소는 DB `document_pages`(마이그레이션 신예림)입니다. `PageStore`(`save`·`get`·`latest`)만 구현하면 바꿀 수 있습니다. 지금은 `JsonDirPageStore`(로컬 JSON)와 `InMemoryPageStore`(테스트)가 있습니다.
- 저장 키는 `(document_id, sha256)`입니다. PDF가 바뀌어도 `document_id`가 같을 수 있어서 해시별로 따로 저장합니다.
- `parser_version`: `pymupdf{바인딩}-mupdf{엔진}-v{추출 방식}` (예: `pymupdf2.1-mupdf1.28.6-v1`)

## 청커 (`chunker`)

파서가 돌려준 `list[ParsedPage]`를 검색 청크로 나눕니다. 결과 필드는 DB `document_chunks`와 같은 이름입니다
(`document_id`, `document_sha256`, `chunk_index`, `page_start`, `page_end`, `section_path`, `text`, `index_text`, `chunker_version`).
임베딩·검색은 여기서 하지 않습니다.

`max_chars=800`은 **엄격한 상한이 아니라 목표 길이**입니다(공백 제외). 긴 문단·표 행은 경계 보존을 위해 목표 길이를 초과할 수 있습니다.

```python
from chunker import fixed_size_chunks, structure_chunks

chunks = structure_chunks(service.get_document_pages(ref))   # 절·표·문단 경계 보존 (max_chars=800, 공백 제외)
baseline = fixed_size_chunks(service.get_document_pages(ref)) # 글자 수로만 자르는 비교 기준선 (size=500, 공백 포함)
```

| 항목 | 내용 |
|---|---|
| `text` | 원문 그대로. 한 문서의 청크 `text`를 `chunk_index` 순서로 이으면 원문과 같음 (누락·중복·겹침 없음) |
| `index_text` | 색인용. 식별 정보 없는 반복 머리글·바닥글만 제거. 문서번호·버전·제품코드·Lot·변경번호가 든 줄은 보존. LLM 문맥(Contextual Retrieval)은 넣지 않음 |
| Fixed-size 예외 | 기본 500자(공백 포함)로 자르되, 공백 또는 고정 문구만 남아 색인할 내용이 없는 조각은 이웃 청크에 합침. 이 경우 500자를 초과할 수 있음 |
| 절 제목 | `N. 제목`, `N.M 제목` (40자 이하, 열 간격 없음). 번호가 붙은 표 행은 제목으로 보지 않음 |
| 표 | 이어진 표 행은 한 묶음. `max_chars`보다 큰 표만 **행 경계에서** 나눔 (행 안은 자르지 않음) |
| 한계 | 문단 하나가 `max_chars`보다 커도 자르지 않음 (더미 109건에서 최대 802자). 규칙은 더미 109건의 템플릿 기준이라 다른 양식의 문서에서는 다시 확인이 필요함 |


### 더미 109건 검증 (2026-11-05)

Python 3.12.10, `pymupdf2.1-mupdf1.28.6-v1`, PDF 109건·451쪽 기준입니다.
Gold Set dev/holdout은 사용하지 않았습니다. 길이는 바이트가 아닌 Python 문자열 문자 수입니다.

| 측정 | Structure-aware | Fixed-size |
|---|---:|---:|
| 청크 수 | 1,393 | 1,331 |
| 원문 길이 최소 / 평균 / 중앙값 / P95 / 최대 (공백 포함) | 91 / 462.66 / 434 / 967 / 1,651 | 1 / 484.21 / 500 / 500 / 634 |
| 원문 길이 최소 / 평균 / 중앙값 / P95 / 최대 (공백 제외) | 65 / 242.94 / 221 / 455 / 802 | 1 / 254.26 / 252 / 366 / 391 |
| 색인 길이 최소 / 평균 / 중앙값 / P95 / 최대 (공백 포함) | 91 / 429.19 / 423 / 902 / 1,651 | 1 / 449.18 / 500 / 500 / 501 |
| 식별자 누락 청크 | 0 | 0 |
| 제거 문자 수 (공백·줄바꿈 포함) | 46,628 | 46,628 |
| 표 행 중간 분할 | 0 | 704 |

- 두 방식 모두 원문 복원·연속 구간·페이지 범위·문서 ID·해시 검증을 통과했습니다.
- 삭제 허용 목록은 페이지의 첫·마지막 비공백 줄에서 독립적으로 판별합니다. 이 구간만 뺀 정확한 문자열과 각 `index_text`를 비교하며, 청크 중간에서 잘린 고정 문구도 원문 좌표로 검증합니다. 식별자는 중복 출현 횟수와 청크 경계를 넘는 원문 위치까지 확인합니다.
- 식별 정보 없는 머리글 148줄과 바닥글 316줄을 제거했습니다. 식별 정보가 있는 머리글·바닥글과 본문의 같은 문구는 남깁니다.
- Structure-aware는 절 제목 1,326개와 모든 원문 줄 경계를 보존했습니다. 공백 제외 800자를 넘는 청크는 2개(최대 802자)입니다.
- Fixed-size는 구조를 보지 않는 기준선으로, 줄 중간 분할 1,179건·표 행 중간 분할 704건이 있습니다. 바닥글 조각만 담긴 20개 청크를 이웃에 합쳤으며, 원문은 버리지 않았습니다. 한 글자짜리 작은 청크도 남을 수 있습니다.
- 본문 전체가 고정 문구뿐인 입력은 원문 청크를 보존하되 `index_text`가 비어 있을 수 있습니다. 이번 109건에는 빈 색인 청크가 없습니다.
- 이 검증은 파서 추출 문자열의 보존에 대한 것입니다. PDF 시각적 배치·OCR·임의 양식에서의 절/표 인식 정확도를 보장하지 않습니다.
- PR 전 `origin/main` `0c20e6b`를 확인했습니다. 기존 `ai/`, Rule Engine·청크 DB 모델은 같고 새 파일 경로도 겹치지 않습니다. 최신 Context Checker와 대응 단위 테스트를 파일 교체 없이 메모리·임시 테스트 경로에서 실행하여 AI 56개와 단위 22개, 총 78개 통과를 확인했습니다. main 병합이나 rebase는 하지 않았습니다.

## 테스트

Python 3.12 가상환경에서 실행합니다 (저장소 루트 기준, `.venv`는 커밋하지 않음).

```bash
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r ai/requirements.txt
.venv/Scripts/python -m pytest ai/tests
```

- `test_pdf_parser.py`: 합성 PDF로 §5-F 조건별 확인 (순서, 빈 페이지, 표, 해시 불일치, 미파싱, 파일 변경 등)
- `test_dummy_pdfs.py`: 더미 PDF 109건(451쪽) 파싱·저장·재조회
- `test_context_checker_link.py`: 파서를 Context Checker의 `page_source`로 연결 (backend 코드는 import만 함)
- `test_chunker.py`: 청커 규칙별 확인 (원문 복원, 절 경계, 표 행 보존, 머리글·바닥글, 오류 입력)
- `test_chunker_dummy.py`: 더미 109건을 파서 → 청커로 처리 (원문 복원, 페이지 범위, 절 경계 보존, 크기 분포)

통계 재현 (출력의 P95는 nearest-rank):
```bash
.venv/Scripts/python -m pytest ai/tests/test_chunker_dummy.py -k measurements -q -s -p no:cacheprovider
```

최종 실행 결과: `ai/tests` **56 passed**, `tests/backend/rules/test_context_checker.py` **22 passed**.
두 묶음은 기존 `conftest` 모듈 이름 충돌을 피하기 위해 별도 프로세스로 실행했습니다.
추가 Context Checker 단위 테스트에는 기존 `backend/requirements.txt`의 SQLAlchemy·Alembic도 필요합니다.
DB를 사용하는 테스트는 실행하지 않았습니다.
