# Back Room internal PDF viewer

Base: main `8481d69` (#56 merged, #52 closed). Search remains MOCK. Only the
internal PDF file API from #62 is connected in this feature. No search API,
Front Room presentation, approval UI, or BackRoom Context changes are included.

## Connection

`BackRoomPage` mounts `InternalPdfSearchPanel`. It reads the existing Context
actor and Action Item, memoizes `createInternalPdfResolver`, and passes it into
the existing SearchPanel/BackRoomPdfEvidenceViewer/PdfEvidenceViewer chain.
The original SearchPanel still accepts an injected resolver and is not duplicated.
Evidence-panel document selection/submission/exclusion is unchanged.

1. Choose an ASSIGNED/COLLECTING Action Item and run Mock search.
2. Select a result with **PDF 열람**; this passes its full DocRef, title and page.
3. **PDF 열기** makes the real internal file request. Viewing does not register
   evidence, add a candidate, approve a document, or decide eligibility.
4. Missing/invalid document ID, version or SHA-256 disables open. The adapter
   independently blocks missing Action Item/actor information before fetch.
5. Closing, changing document/item/actor/results, removing the resolver, or
   unmounting removes the frame, aborts pending work and revokes owned Blob URLs.
   Reopening requests the file again. Loading has a 20-second timeout.

## #62 contract

```text
GET /api/v1/documents/{document_id}/file
  ?action_item_id=<UUID>&version=<version>&sha256=<64 hex characters>
Accept: application/pdf
X-Actor-Id: <Context actor.actor_id>
X-Actor-Role: <Context actor.role>
X-Actor-Department: <Context actor.department_code, when present>
```

The adapter uses the existing VITE_API_BASE_URL and API_PREFIX. It does not
construct a public file URL from an ID. Fetch uses no-store, rejects redirects,
and passes AbortSignal. Only a 200 application/pdf response is read as a Blob.
The Viewer creates/revokes its own local object URL and applies #page=N. Unknown
pages start at 1; Mock snippets/pages are not invented.

| HTTP | Viewer outcome |
|---|---|
| 403 | Permission denied; no error body read, no Blob/frame, selected Viewer title/DocRef hidden |
| 404 | Document not found |
| 409 | Version/hash mismatch; refresh document information before retrying |
| 503 | File service/storage unavailable |
| 422 | Invalid/missing request information |
| Other failure / network / invalid MIME | Generic display error, no raw server details |

The adapter never displays server error bodies, paths or filenames.
Viewer metadata stays redacted after closing a denied document, until a new
successful authorization or a different document/context is selected. Existing
Mock search titles remain explicitly unverified Mock search data; a file denial
does not turn that list into an ACL-authorized real search result.

Server ownership (신예림): ACL, version/hash and actual bytes validation,
DOCUMENT_VIEWED / ACCESS_DENIED Audit records. Client validation is request
shape validation, not authorization. Internal viewing is not external release:
Front Room presentation must use its separate Release Gate-backed endpoint.

## Current environment and actor

No login/user provider is added. The existing BackRoomPage TEMP_ACTOR remains
`demo-user`, role `TBD`, department null, and is passed unchanged. #62's header
actor transport and search grant table are MOCK simulation policy, not real
identity authentication. There is no privilege fallback or owner-department
filter. When real identity is available, the Context owner must supply it.

A running backend, DOCUMENT_STORAGE_PATH and matching database Action Item plus
DocRef are required. The current search and Action Item list are still Mock;
those IDs need not exist in a separately seeded backend. Such requests show the
real server's 404/409/503 outcome; no synthetic PDF is substituted in the app.
Set up matching simulation data with the API owner rather than bypassing checks
or flipping the shared USE_MOCK switch for unrelated features.

## Verification

```sh
cd frontend
npm ci
npm run typecheck
npm run build
npm test
```

All 76 frontend tests pass (53 existing + 13 adapter + 10 new integration).
New adapter tests verify the actual request
contract/status mapping with mocked fetch. New component integration tests use
the real adapter with mocked HTTP, verifying page 2, close/item/actor/unmount
cleanup, invalid DocRef and denial redaction. Synthetic PDF fixtures never map
to real documents or act as a runtime fallback.

Backend #62 tests can be run separately with an isolated PostgreSQL database:
`pytest tests/backend/api/test_document_file_api.py`. Their migration fixture
DESTROYS the selected test DB, so never point TEST_DATABASE_URL at a development
or shared database. These real FastAPI/TestClient tests are distinct from the
frontend mocked-HTTP tests and from a full browser end-to-end test.

The existing 12 #62 API tests passed locally in an isolated Linux Python 3.12
container and dedicated PostgreSQL, with source mounted read-only. An initial
Windows attempt failed in fixture setup because Alembic read its UTF-8 ini as
CP949; no backend files were changed to work around it. Native browser PDF
rendering and a full browser→API end-to-end run have not been verified.

Browser-native PDF rendering/page fragments vary by browser. jsdom iframe load
only proves the frame event, not successful PDF parsing. The UI also has a
manual display-failure action. This feature adds no PDF library or new package.
