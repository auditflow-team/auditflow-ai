# PDF 페이지 적재

`ingest_document_pages.py`는 기존 `PdfPageService(InMemoryPageStore())`의 결과를
PostgreSQL `public.document_pages`에 저장하는 단일 문서용 명령입니다.
DB 조회 PageStore, Context Checker 연결, 검색 runtime은 구현·변경하지 않습니다.
기존 backend/ai requirements를 사용하며 추가 의존성·스키마 변경은 없습니다.

## 실행

backend 디렉터리에서 실행합니다. 연결 URL은 명령행에 직접 쓰지 않고 지정한 환경변수에서
읽습니다. 기본 연결 대상은 없으며 DB 이름도 명시해야 합니다.

```powershell
python -m scripts.ingest_document_pages --database-url-env DATABASE_URL `
  --database-name <명시적으로 선택한 DB 이름> --storage-dir <PDF 저장 디렉터리> `
  --document-id <documents.id UUID> --version <documents.version> --sha256 <documents.sha256>
```

현재 작업에서는 운영 DB 및 기존 RAG DB에 실행하지 않았습니다. 실제 적재는 별도 승인 대상입니다.
성공 시 JSON으로 UUID, SHA, 전체 페이지 수, parser_version, `written` 또는 `unchanged`를 출력합니다.
오류는 예외와 0이 아닌 종료 코드로 처리하며 자동 재시도·메타데이터 갱신은 하지 않습니다.

## 저장 보장

1. UUID·version·소문자 SHA-256 형식을 검사하고 `documents`의 같은 DocRef를 확인합니다.
2. 등록된 `file_name`이 저장 디렉터리 내부의 PDF인지 검사합니다. 추출은 기존 파서만 수행합니다.
3. 실제 PDF 해시를 파싱 전후에 확인하고, PDF의 물리 페이지 수와 추출 결과 수를 대조합니다.
   중간·마지막 빈 페이지도 저장합니다. 페이지는 반드시 정수 `1..N`이며 모든 페이지의
   DocRef와 parser_version이 동일해야 합니다. parser_version은 실행 중인 파서 버전이고
   기존 VARCHAR(32)에 들어가야 합니다. 길이가 넘으면 저장하지 않고 오류로 멈춥니다.
4. 쓰기 트랜잭션에서 DB 이름을 다시 확인하고 `documents` 행을 `FOR UPDATE`로 잠급니다.
   UUID·version·SHA를 재검증하며 file_name·updated_at을 포함한 행 전체를 처음 읽은 값과 비교합니다.
   잠금을 기다리는 동안 변경된 메타데이터와 PDF도 다시 확인합니다.
5. 기존 `(document_id, document_sha256)`의 전체 페이지가 번호·원문·파서 버전까지 같으면
   쓰지 않습니다. 재실행해도 parsed_at을 포함한 모든 저장 필드가 그대로입니다.
6. 다르면 해당 ID·SHA의 모든 페이지를 삭제하고 전체 결과를 한 트랜잭션으로 INSERT합니다.
   실패하면 삭제와 INSERT가 모두 rollback됩니다. 동일 ID·SHA의 잔여 페이지가 제거되며
   다른 SHA 및 다른 문서의 페이지는 보존합니다. 새 결과에는 파서의 같은 parsed_at을 저장합니다.

`documents`와 `document_chunks`를 쓰거나 RAG 색인·임베딩을 실행하지 않습니다.
이 명령으로 동시에 실행하는 동일 문서 적재는 documents 행 잠금으로 직렬화됩니다.
별도의 쓰기 구현도 동일 잠금 규칙을 따라야 합니다.
파일 시스템과 DB 사이의 분산 트랜잭션은 없으므로 원본 PDF는 적재 중 임의 교체하지 않아야 합니다.
해시 재확인 이후의 파일 변경까지 DB 행 잠금이 막아 주는 것은 아닙니다.

## 전용 PostgreSQL 테스트

`ai/tests/test_document_pages_postgres.py`는 `tests/backend/conftest.py`의 `migrated_db`를
사용하지 않으며 Alembic을 실행하지 않습니다. 테스트 대상은 다음의 전용 임시 DB로 제한됩니다.

- `postgresql+psycopg`, `127.0.0.1:55439`
- DB `auditflow_document_pages_test`, 사용자 `page_ingest_test`
- URL query 옵션 금지. 접속 후 DB·사용자를 재확인하고 public 테이블이 없는지 확인
- 매 테스트에 무작위 스키마를 생성해 기존 Document/DocumentPage 모델 테이블만 생성
- 테스트 엔진에서 고정 SQL의 public 접두어를 해당 스키마로 바꾸고, 종료 시 그 스키마만 삭제
- 운영·RAG DB 및 기본 DATABASE_URL/TEST_DATABASE_URL로 fallback하지 않음

예시 전용 컨테이너는 기존 컨테이너·볼륨과 연결하지 않습니다. 같은 이름이나 포트가 이미
사용 중이면 다른 DB를 재사용하지 말고 중단합니다.

```powershell
docker run --detach --rm --name auditflow-document-pages-test-d665fdb `
  --label auditflow.task=document-pages-ingestion --publish 127.0.0.1:55439:5432 `
  --env POSTGRES_DB=auditflow_document_pages_test --env POSTGRES_USER=page_ingest_test `
  --env POSTGRES_HOST_AUTH_METHOD=trust --tmpfs /var/lib/postgresql/data postgres:16
```

외부에 노출하지 않는 폐기용 로컬 컨테이너의 trust 인증 예시입니다. 저장소 루트에서:

```powershell
$env:DOCUMENT_PAGES_TEST_URL='postgresql+psycopg://page_ingest_test@127.0.0.1:55439/auditflow_document_pages_test'
python -m pytest ai/tests/test_document_pages_ingestion.py ai/tests/test_document_pages_postgres.py ai/tests/test_pdf_parser.py -q
```

통합 테스트는 설정이 없거나 대상 검증이 실패하면 skip하지 않고 실패합니다.
CLI smoke 테스트는 검증된 동일 테스트 서버에 무작위 이름의 별도 DB를 만들고,
실제 subprocess 명령으로 적재·멱등성·잘못된 DB 이름 거부를 검사한 뒤 해당 DB만 삭제합니다.
CI의 python-ai job도 위 전용 PostgreSQL 서비스를 사용하므로 `ai/tests` 수집에 포함됩니다.
컨테이너 종료 전 생성한 컨테이너 ID·라벨을 확인하고 그 컨테이너만 종료합니다.

## 신예림님과 합의할 조회 계약 (제안, 미확정)

- `get_document_pages(ref)`는 요청 UUID·version·SHA와 현재 documents를 대조하고
  해당 ID·SHA의 페이지만 page 오름차순으로 반환합니다. 과거 해시로 fallback하지 않습니다.
- 반환 페이지의 원문·빈 페이지·parser_version을 보존하고 DocRef UUID 타입도 맞춥니다.
  미적재·불일치는 빈 리스트 대신 명시적 오류를 반환합니다.
- 저장 완료는 문서 전체 단위입니다. 조회도 메타데이터와 페이지를 일관된 스냅샷으로 읽어야 합니다.
- 스키마에는 파싱 당시 version·source_path·전체 페이지 수가 없습니다. 현재 documents의
  version/file_name에서 재구성할지, PageStore 대신 직접 PageSource를 구현할지 조회 담당자가 정해야 합니다.
  현재 version을 조인하는 것만으로 과거 파싱 당시 version이 증명되지는 않습니다.
- 동일 ID·SHA에는 한 파서 결과만 존재합니다. 파서 버전 변경으로 원문이 달라지면 기존
  검색 청크와 맞지 않을 수 있으며, 별도 승인된 검색 검증·재색인 작업으로 다뤄야 합니다.

이 문서는 적재기의 구현 사실과 연동 제안만 설명하며 기존 contracts 및 조회 동작을 변경하지 않습니다.
