# Context Checker 사용법 (초안)

담당: 신예림 · 상태: **초안** · 코드: `backend/app/governance/context_checker.py`, 평가: `backend/scripts/evaluate_context.py`

메타데이터만으로는 알 수 없는 **본문에 적힌 첨부·원자료 누락**을 판정합니다. 판정 결과는 `DOC_MISSING`(BLOCKING)입니다. 필수 첨부 누락·원자료 일부 누락을 `DOC_MISSING`으로 보는 것은 더미 데이터 README §5에서 2026-11-05에 확정했습니다.

## 1. 쓰는 법

```python
from app.governance.context_checker import check_document_text

findings = check_document_text(DocRef(...), body_text)   # 본문 텍스트(문자열)를 넣음
```

- 입력은 **본문 텍스트**이고, PDF를 직접 읽지 않습니다. 본문 텍스트를 어디서 받을지(최윤지 파서의 추출 결과 등)는 협의 중입니다(TBD). 그래서 새 라이브러리를 추가하지 않았습니다.
- 걸린 문장을 finding 메시지에 그대로 남깁니다. 사람이 근거를 바로 확인할 수 있게 하기 위해서입니다.
- 본문이 비어 있으면 통과시키지 않고 `POTENTIAL_GAP`(WARNING, `CTX-00`)을 냅니다 (fail-closed).

### 파서 연결 (2026-11-05 최윤지와 합의)

파서가 `get_document_pages(ref: DocRef) -> list[ParsedPage]`를 제공하고, `ParsedPage`는 `document`(DocRef), `page`, `text`, `parser_version`을 가집니다. 함께 정한 조건은 다음과 같습니다.
- `text`에는 원문 추출 텍스트만 담습니다. 색인용 Contextual 문맥(LLM 생성)은 넣지 않습니다.
- 해시가 다르거나 아직 파싱 전이면 빈 리스트가 아니라 오류를 냅니다.
- `page`는 1부터 오름차순입니다. 표 안의 텍스트도 포함합니다. 미리 파싱해 둔 결과를 읽습니다.

증빙 제출은 `submit_evidence(..., page_source=get_document_pages)`처럼 페이지를 가져오는 함수를 받습니다. 파서 코드에 의존하지 않으려고, 필요한 속성만 Protocol(`ParsedPageLike`)로 적었습니다.

| 상황 | 처리 | `VALIDATION_RUN.context_check` |
|---|---|---|
| `page_source` 없음 (파서 연결 전) | 본문 검사를 하지 못했으므로 조용히 넘어가지 않고 `POTENTIAL_GAP`(WARNING, `CTX-NA`) 1건을 남깁니다 (2026-11-05 유수환 요청). WARNING이라 진행은 막지 않습니다 | `status: NOT_CONNECTED` |
| 본문에 누락 상태가 적혀 있음 | `DOC_MISSING`(BLOCKING). 근거에 페이지 번호(`p.N`, 페이지 경계면 "페이지 경계")를 남깁니다. | `status: RUN`, `parser_versions` |
| 파서 오류 (해시 불일치·미파싱 등) | 판정을 보류하고 `POTENTIAL_GAP`(WARNING, `CTX-00`)을 남깁니다. QA가 확인합니다. | `unavailable_documents`에 문서 ID |
| 다른 버전의 페이지가 섞임, 텍스트가 비어 있음 | `POTENTIAL_GAP`(WARNING, `CTX-00`) | `status: RUN` |

- API(`POST /api/v1/action-items/{id}/evidence/submit`)는 기본으로 DB `document_pages`를 읽습니다 (`app.governance.document_pages.db_page_source`, 2026-11-09 전환). [임시] 환경변수 `PARSED_PAGES_DIR`가 있으면 파서(`PdfPageService` + `JsonDirPageStore`)의 JSON 결과를 대신 읽습니다 (`backend/app/api/page_source.py`).
- DB 읽기(`load_document_pages`) 규칙: `document_pages`에는 version·source_path가 없으므로 **`documents`의 현재 버전·해시**가 요청 DocRef와 같아야 하고(아니면 `StaleDocRef`), 원본 PDF 파일은 읽지 않습니다(2026-11-09 최윤지 권장). 그 해시로 파싱한 페이지만 읽으며(예전 파일 페이지는 섞지 않음), 페이지가 1부터 빠짐없어야 하고(`IncompletePages`), 한 문서의 페이지는 같은 `parser_version`이어야 합니다(`MixedParserVersions`). 페이지가 없으면 `PagesNotStored`. 모두 빈 목록·다른 텍스트로 대신하지 않고, 본문 검사가 '본문을 받지 못함'(POTENTIAL_GAP, CTX-00)으로 남깁니다.
- 권한은 이 함수가 아니라 부르는 쪽이 확인합니다 (증빙 선택·제출의 검색 ACL, [acl.md](acl.md)).
- 적재(PDF → `document_pages`)는 최윤지 담당입니다(2026-11-09 합의): 문서 버전 1건의 페이지 전체를 원자적으로 저장하고 `documents`의 버전·해시를 검증하며, 실패하면 전체 rollback합니다. 이 모듈은 읽기만 합니다.
- 검색 청크(`document_chunks`)에는 `parser_version`이 없어, 같은 파일을 다른 파서 버전으로 다시 파싱하면 청크 본문과 페이지 본문이 어긋날 수 있습니다. 본문 검사는 VALIDATION_RUN에 문서별 `parser_versions`를 남깁니다. 청크에 파서 버전을 기록할지는 최윤지와 협의 (**TBD**, 스키마 변경 필요).
- **본문에 적힌 누락을 BLOCKING으로 막으려면 파서가 연결돼야 합니다.** 미연결 경고(WARNING)만으로는 진행이 막히지 않습니다.
- 파서 오류의 종류는 파서 구현에서 정합니다. 그래서 종류와 상관없이 판정을 보류하고, 오류 이름과 메시지를 근거에 남깁니다.

## 2. 규칙

정상 문서도 "누락된 경우에는 …", "누락 여부를 확인"처럼 **절차·조건**을 설명할 때 같은 단어를 씁니다. 더미 데이터에서는 PASS 86건 중 85건에 '누락·부적합·미완료'가 나옵니다. 그래서 단어가 아니라 **현재 상태를 단정하는 표현**만 잡습니다.

| 규칙 | 잡는 표현 | 예 |
|---|---|---|
| CTX-01 | 누락 건수가 1건 이상 (0건은 누락 없음). 쌍점·한글 수사(한~열)도 포함 | "누락 1건", "누락: 2건", "누락 두 건" |
| CTX-02 | 완전성 판정이 실패·부적합 | "완전성은 실패다", "완전성 검토는 부적합" |
| CTX-03 | 누락된 상태라고 단정 (조건문 '누락된 경우'는 제외) | "일부가 누락되어", "누락된 상태" |
| CTX-04 (WARNING) | CTX-01·03에 걸린 문장이 **과거 누락이 보완됐다**고 적음(`보완되었/됐/됨/완료/했`) → 막지 않고 `POTENTIAL_GAP`으로 사람 확인. 같은 문장에 남은 누락 표시(`일부만`, `건만`, `아직`, `미보완`, `남아`, `않았/않음/않은`)가 있으면 그대로 `DOC_MISSING` | "이전 개정본에서는 누락 1건이 있었으나 보완되었다" |

- 규칙 세트 버전: `2026.11.11-context-draft2` (이전 `2026.11.05-context-draft`). `VALIDATION_RUN.context_check.rule_set_version`에 남습니다.
- 문장은 마침표·물음표 등으로 나누고, 끝 표시가 없는 표·목록에서는 걸린 곳 앞뒤 80자까지만 봅니다. 같은 규칙이 여러 곳에 걸리면 **현재 누락**인 곳을 근거로 씁니다(과거형 문장이 다른 문장의 현재 누락을 가리지 않음).
- 문장만 보고 "보완 완료"를 확정할 수는 없어서, 통과로 지우지 않고 WARNING으로 남깁니다.

## 3. 평가 (더미 109건)

**측정 조건**
- 날짜·환경: 2026-11-05, 로컬
- 데이터: PR #13 힌트 제거본 + PR #21 DOC-078 수정본
- 텍스트 추출: `pdftotext -layout` (poppler, 측정용으로만 사용하고 프로젝트 의존성은 아님)

```bash
cd backend
python -m scripts.evaluate_context --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --texts <DOC-xxx.txt 폴더>
```

| 지표 | 값 |
|---|---|
| 혼동행렬 | TP 3 · FP 0 · FN 0 · TN 106 |
| 정밀도 / 재현율 | 1.000 / 1.000 |
| 탐지 | DOC-025 (CTX-01·02·03), DOC-041 (CTX-01·02·03), DOC-078 (CTX-01·03) |

**해석할 때 주의할 점**
- 규칙은 이 데이터를 **본 뒤에** 만들었고, 누락 문서(양성)는 3건뿐입니다. 이 수치를 처음 보는 데이터에서의 성능으로 보면 안 됩니다.
- 만드는 중에 CTX-01이 "누락 **0건**"(PASS 2건)을 잡는 오탐이 있어서, 1건 이상만 잡도록 고쳤습니다.
- 2026-11-11 개정(CTX-01 확장·CTX-04) 뒤 같은 명령으로 다시 쟀고, 결과가 위 표와 같았습니다(TP 3 · FP 0 · FN 0 · TN 106). 더미 109건 본문에서 새 CTX-04 경고는 0건입니다.
- DOC-078은 처음에 "…누락된 상태를 **모사한다**"라는 메타 문장 하나로만 탐지됐습니다. PR #21에서 실제 기록 형태("…누락된 상태다(누락 2건)")로 바뀐 뒤에는 CTX-01·03 두 규칙으로 탐지됩니다.
