// Front Room 문서 제시 resolver 테스트 (담당: 유수환). 서버 판정을 흉내 내지 않고, 응답을 뷰어 상태로 옮기는지만 봅니다.
import { describe, expect, it, vi } from "vitest";
import type { DocRef } from "@/shared/contracts";
import { blockMessage, createPresentationResolver, presentationPath, type PresentationBlock } from "./presentation";

const ref: DocRef = { document_id: "doc-1", version: "v1", sha256: "a".repeat(64) };
const scope = { auditSessionId: "s-1", actionItemId: "ai-1", actor: { actor_id: "demo-user", role: "TBD", department_code: null } };

function errorResponse(status: number, code: string, reason?: string) {
  return new Response(JSON.stringify({ error: { code, message: code, details: reason ? { reason } : {}, request_id: "r" } }), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function setup(response: Response | Error) {
  const fetchImpl = vi.fn(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  const blocks: (PresentationBlock | null)[] = [];
  const resolve = createPresentationResolver(scope, (b) => blocks.push(b), fetchImpl as unknown as typeof fetch);
  return { fetchImpl, blocks, resolve };
}

describe("presentation resolver", () => {
  it("builds the agreed path with session, Action Item and full DocRef", () => {
    const path = presentationPath(scope, ref);
    expect(path.startsWith("/api/v1/document-presentations/doc-1/file?")).toBe(true);
    const q = new URLSearchParams(path.split("?")[1]);
    expect(Object.fromEntries(q)).toEqual({ audit_session_id: "s-1", action_item_id: "ai-1", version: "v1", sha256: "a".repeat(64) });
  });

  it("sends actor headers and the abort signal", async () => {
    const { fetchImpl, resolve } = setup(new Response(new Blob(["%PDF"], { type: "application/pdf" }), { headers: { "content-type": "application/pdf" } }));
    const signal = new AbortController().signal;
    await resolve(ref, signal);
    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.headers).toEqual({ "X-Actor-Id": "demo-user", "X-Actor-Role": "TBD" });
    expect(init.signal).toBe(signal);
  });

  it("returns the PDF blob with the same DocRef when allowed", async () => {
    const { resolve, blocks } = setup(new Response(new Blob(["%PDF-1.4"]), { headers: { "content-type": "application/pdf" } }));
    const result = await resolve(ref, new AbortController().signal);
    expect(result.status).toBe("allowed");
    if (result.status !== "allowed" || result.source.kind !== "blob") throw new Error("expected blob");
    expect(result.document).toEqual(ref);
    expect(result.source.blob.type).toBe("application/pdf");
    expect(blocks).toEqual([null]);
  });

  it.each([
    [403, "ACCESS_DENIED", "NOT_APPROVED", "forbidden", "NOT_APPROVED"],
    [403, "ACCESS_DENIED", "NOT_SUBMITTED_EVIDENCE", "forbidden", "NOT_SUBMITTED_EVIDENCE"],
    [409, "INVALID_STATE_TRANSITION", undefined, "forbidden", "INVALID_STATE_TRANSITION"],
    [409, "HASH_MISMATCH", undefined, "forbidden", "HASH_MISMATCH"],
    [404, "NOT_FOUND", undefined, "not-found", "NOT_FOUND"],
    [503, "FILE_UNAVAILABLE", "FILE_STORE_NOT_CONFIGURED", "unavailable", "FILE_STORE_NOT_CONFIGURED"],
  ])("maps HTTP %i %s (%s) to %s and reports the reason", async (status, code, reason, viewer, shown) => {
    const { resolve, blocks } = setup(errorResponse(status, code, reason));
    const result = await resolve(ref, new AbortController().signal);
    expect(result.status).toBe(viewer);
    expect(blocks).toEqual([{ status, reason: shown }]);
  });

  it("does not show a non-PDF success body", async () => {
    const { resolve, blocks } = setup(new Response("{}", { headers: { "content-type": "application/json" } }));
    expect((await resolve(ref, new AbortController().signal)).status).toBe("unavailable");
    expect(blocks[0]?.reason).toBe("NOT_PDF");
  });

  it("rethrows aborts and reports other network failures as unavailable", async () => {
    const abort = Object.assign(new Error("aborted"), { name: "AbortError" });
    await expect(setup(abort).resolve(ref, new AbortController().signal)).rejects.toBe(abort);
    const net = setup(new TypeError("Failed to fetch"));
    expect((await net.resolve(ref, new AbortController().signal)).status).toBe("unavailable");
    expect(net.blocks[0]?.reason).toBe("NETWORK_ERROR");
  });

  it("explains every Release Gate exclusion reason in Korean", () => {
    for (const reason of ["NOT_APPROVED", "APPROVAL_REVOKED", "VERSION_MISMATCH", "HASH_MISMATCH", "ACL_DENIED", "NOT_SUBMITTED_EVIDENCE"]) {
      expect(blockMessage({ status: 403, reason })).not.toContain(reason);
    }
    expect(blockMessage({ status: 403, reason: "SOMETHING_NEW" })).toContain("SOMETHING_NEW");
  });
});
