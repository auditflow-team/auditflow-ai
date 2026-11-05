# ai/ — 파싱·검색 (담당: 최윤지)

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
