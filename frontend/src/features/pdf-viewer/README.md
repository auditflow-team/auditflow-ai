# Back Room PDF Evidence Viewer

Integration base: `48be737`. PR #52 is **OPEN** and is not included in main.
The separate `feature/search-pdf-integration` worktree contains #52's existing
search-panel files and the uncommitted Viewer files, without committing or
merging either branch. `BackRoomPage` mounts the existing `SearchPanel`, which
now renders `BackRoomPdfEvidenceViewer`. Context and evidence-panel files are
unchanged. There is one search list and one Viewer implementation.

## Use

`PdfEvidenceViewer` takes the existing `DocRef`, a title, an optional physical
PDF page from `SearchHit.page`, a scope key, and an optional trusted resolver:

```tsx
<PdfEvidenceViewer
  evidence={{ title: hit.title, document: hit.document, page: hit.page }}
  scopeKey={JSON.stringify([sessionId, actionItemId, actor])}
  resolvePdf={resolveAuthorizedPdf}
/>
```

The file adapter implements this **local frontend interface**, not a new backend
contract. It must check the current server authorization and exact DocRef on
every open/retry, before returning a source:

```ts
const resolveAuthorizedPdf: ResolvePdf = async (document, signal) => {
  // Call the file owner's agreed client here, once its contract is available.
  // No endpoint is supplied or inferred by this feature.
  // Return { status: "forbidden" | "not-found" | "unavailable" } as appropriate.
  return { status: "allowed", document, source: { kind: "blob", blob: authorizedPdfBlob } };
};
```

The source is either an `application/pdf` Blob or a server-authorized absolute
HTTPS URL (same-origin HTTP is supported for local development). Arbitrary data,
JavaScript, file and externally supplied blob URLs are rejected. The viewer
owns and revokes URLs it creates for Blobs. For URL sources, URL expiry and
invalidation are the adapter/server's responsibility. The viewer does not
fetch, build public URLs, infer permissions, or cryptographically verify file
bytes; matching returned DocRef values is a guard against adapter mix-ups.

Keep the resolver reference stable, and change `scopeKey` whenever the session,
Action Item, actor or authorization context changes. No file request is made
until **PDF 열기** is clicked. Closing removes the iframe and releases Blob
resources; reopening requests fresh authorization. Resolution is aborted on
close/unmount and late responses are ignored. Loading times out after 20 seconds.
Removing `resolvePdf` (`undefined` or `null`) also resets the Viewer immediately,
aborts pending work and revokes any owned Blob URL once. Restoring the resolver
starts closed; opening again requests fresh authorization.

## Integrated search flow

1. Choose an ASSIGNED/COLLECTING Action Item and run the existing Mock search.
2. Click **PDF 열람** on a result to select its DocRef/title/page in the Viewer.
3. Click the Viewer's **PDF 열기** to resolve and display the authorized PDF.
   With no resolver, it remains disabled and displays API/ACL-pending guidance.
   The normal Back Room page intentionally supplies no resolver yet.
4. **후보로 보내기** remains a separate action: selection/viewing never registers
   evidence or automatically adds a candidate. Candidate changes do not reload
   an already opened PDF.
5. Changing the selected result resets the previous Viewer. Starting another
   search clears the Viewer immediately, including on empty/error responses or
   while loading. Action Item/session/actor/search-status changes remount search
   state and close the Viewer, so A → B → A never reopens an old document.
6. Mock results in #52 have no page or snippet. They remain marked missing;
   omitting page opens at physical page 1. An actual response's page is used
   when available. The isolated integration test provides page 2 to verify this.

Once the file owner supplies the agreed adapter, pass it as
`<SearchPanel actionItem={selected} resolvePdf={resolveAuthorizedPdf} />`.
The resolver must be bound to the current actor/session and kept stable until
that authorization context changes. Do not replace it with a public URL builder
or the test-fixture resolver in the production page.

The adapter only **reads** Context. Neither component calls `addCandidate`, the
evidence selection API, QA APIs, or any file/search API. There is no dependency
on #52 to compile/test the standalone viewer. The integrated search uses #52's
original files rather than a second implementation. The components add no shared
contract fields and do not require a change to the evidence panel's Mock search
list (its existing search duplication remains a separate coordination task).

## File-owner contract needed before live wiring

`contracts.md §3` lists `/api/v1/documents/{document_id}/file` as PROPOSED.
The inspected governance router does not implement it. Confirm with 신예림:

- Final route/method and how full DocRef, session, Action Item and actor are sent.
- Server-side user/document ACL enforcement for **each open**, independent of
  owner department, relevance score, QA eligibility or release approval.
- Exact version/hash/file integrity checks, 403 vs 404 policy, and error mapping.
- PDF response MIME type; Blob/stream vs authorized URL; authentication headers,
  URL lifetime/revocation, cache policy, CSP/frame permission, and Range support.
- Server-side `DOCUMENT_VIEWED` / `ACCESS_DENIED` Audit Trail ownership.
- This is internal Back Room viewing. Front Room external presentation must use
  its separate Release Gate flow (`contracts §5-G`), not this viewer as a bypass.

Prefer a Blob adapter if the file API needs custom actor/auth headers: an iframe
cannot attach those headers. HTTP failures must be mapped before returning a
source, since browser PDF plugins do not reliably expose HTTP status/error
events. An iframe `load` only indicates the frame loaded, not that a valid PDF
was parsed. The UI therefore also offers **PDF가 보이지 않아요**. Page fragments
(`#page=N`) depend on native browser PDF support; no page-count validation or
PDF parsing library is included.

## Local verification

```sh
cd frontend
npm install --no-package-lock
npm test
npm run typecheck
npm run build
```

`vitest.pdf.config.ts` includes all frontend `*.test.tsx` files. The integrated
worktree runs 13 existing search + 30 Viewer + 10 integration tests (53 total).
The PDF tests use a tiny isolated two-page synthetic Blob built in
`__fixtures__/pdfFixture.ts`; it is never bound to a real evidence document,
served publicly, or imported into the production page. Tests exercise UI events,
fragments, authorization outcomes, cleanup and cancellations. They do not render
native PDF plugin content or prove cross-browser page navigation.

All test sources, dependencies and caches now live in the integration worktree;
test runs do not load or modify the other worktrees.

Test dependencies are declared in `package.json`, including the required
`@testing-library/dom` peer dependency and jsdom environment. They no longer rely
on an ad-hoc `--no-save` install. Existing package ranges were not changed.
There is no tracked lockfile on main or this branch. PR #57 explicitly defers
lockfile ownership to 유수환; this fix therefore does not generate/commit one.
Direct test-tool versions are exact, but the full transitive dependency tree is
not frozen until the shared lockfile is agreed and `npm ci` can be used.

To preview manually in a local test harness, pass a resolver returning
`{ status: "allowed", document: fixtureRef, source: { kind: "blob", blob: createPdfFixture() } }`
with a visibly labeled synthetic fixture title. Never use that resolver for
real search hits or deploy it as a substitute for ACL checks.
