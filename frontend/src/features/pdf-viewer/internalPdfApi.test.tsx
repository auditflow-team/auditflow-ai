import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createInternalPdfResolver } from "./internalPdfApi";
import { createPdfFixture } from "./__fixtures__/pdfFixture";
import type { ActorContext, DocRef } from "@/shared/contracts";

const ref: DocRef = { document_id: "1fd064e6-6abf-56a9-92a7-1aef610b873b", version: "Rev. 2 / final", sha256: "f".repeat(64) };
const itemId = "00000000-0000-4000-8000-0000000000b1";
const actor: ActorContext = { actor_id: "demo-user", role: "TBD", department_code: "QA" };
const signal = () => new AbortController().signal;
function response(status = 200, contentType = "application/pdf") {
  return { status, headers: new Headers({ "Content-Type": contentType }),
    blob: vi.fn().mockResolvedValue(createPdfFixture()),
    json: vi.fn(() => { throw new Error("Do not expose backend error details"); }),
    text: vi.fn(() => { throw new Error("Do not expose backend error details"); }),
  };
}
const fetchMock = vi.fn();
beforeEach(() => { fetchMock.mockReset(); vi.stubGlobal("fetch", fetchMock); });
afterEach(() => vi.unstubAllGlobals());

describe("#62 internal PDF Blob adapter", () => {
  it("sends full DocRef, Action Item and existing actor headers, preserving the abort signal", async () => {
    const reply = response(200, "application/pdf; charset=binary");
    fetchMock.mockResolvedValue(reply);
    const abort = signal();
    const result = await createInternalPdfResolver(itemId, actor)(ref, abort);
    const [url, init] = fetchMock.mock.calls[0];
    const parsed = new URL(url, "http://localhost");
    expect(parsed.pathname).toBe(`/api/v1/documents/${ref.document_id}/file`);
    expect(Object.fromEntries(parsed.searchParams)).toEqual({ action_item_id: itemId, version: ref.version, sha256: ref.sha256 });
    expect(init).toMatchObject({ method: "GET", signal: abort, cache: "no-store", redirect: "error",
      headers: { Accept: "application/pdf", "X-Actor-Id": "demo-user", "X-Actor-Role": "TBD", "X-Actor-Department": "QA" },
    });
    expect(result).toEqual({ status: "allowed", document: ref, source: { kind: "blob", blob: await reply.blob.mock.results[0].value } });
    expect(reply.json).not.toHaveBeenCalled();
  });

  it.each([[403, "forbidden"], [404, "not-found"], [409, "conflict"], [503, "unavailable"], [422, "invalid-request"], [500, "error"]])(
    "maps HTTP %s without reading any error body", async (status, mapped) => {
      const reply = response(Number(status));
      fetchMock.mockResolvedValue(reply);
      expect(await createInternalPdfResolver(itemId, actor)(ref, signal())).toEqual({ status: mapped });
      expect(reply.blob).not.toHaveBeenCalled();
      expect(reply.json).not.toHaveBeenCalled();
      expect(reply.text).not.toHaveBeenCalled();
    },
  );

  it.each(["document_id", "version", "sha256"] as const)("blocks missing %s before making a request", async (field) => {
    expect(await createInternalPdfResolver(itemId, actor)({ ...ref, [field]: "" }, signal())).toEqual({ status: "invalid-request" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("blocks malformed SHA and missing request context, without user fallback", async () => {
    const empty = signal();
    expect(await createInternalPdfResolver(itemId, actor)({ ...ref, sha256: "not-a-hash" }, empty)).toEqual({ status: "invalid-request" });
    expect(await createInternalPdfResolver(null, actor)(ref, empty)).toEqual({ status: "invalid-request" });
    expect(await createInternalPdfResolver(itemId, { ...actor, actor_id: " " })(ref, empty)).toEqual({ status: "invalid-request" });
    expect(await createInternalPdfResolver(itemId, { ...actor, role: "" })(ref, empty)).toEqual({ status: "invalid-request" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects non-PDF responses before reading a Blob", async () => {
    const reply = response(200, "text/html");
    fetchMock.mockResolvedValue(reply);
    expect(await createInternalPdfResolver(itemId, actor)(ref, signal())).toEqual({ status: "error" });
    expect(reply.blob).not.toHaveBeenCalled();
  });

  it("does not swallow cancellation or network errors", async () => {
    const failure = new DOMException("Aborted", "AbortError");
    fetchMock.mockRejectedValue(failure);
    await expect(createInternalPdfResolver(itemId, actor)(ref, signal())).rejects.toBe(failure);
  });
});
