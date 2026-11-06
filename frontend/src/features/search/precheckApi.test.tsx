import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPrecheck, type PrecheckResponse } from "./precheckApi";
import type { ActorContext } from "@/shared/contracts";

const ref = { document_id: "00000000-0000-4000-8000-000000000001", version: "v1", sha256: "f".repeat(64) };
const actor: ActorContext = { actor_id: "demo-user", role: "TBD", department_code: "QA" };
const valid = (): PrecheckResponse => ({ action_item_id: "item", final: false, rule_set_version: "rules-1",
  context_check_status: "RUN", checked_at: "2026-11-06T00:00:00Z", results: [{ document: ref, verdict: "CLEAR", findings: [] }] });
const fetchMock = vi.fn();
beforeEach(() => { fetchMock.mockReset(); vi.stubGlobal("fetch", fetchMock); });
afterEach(() => vi.unstubAllGlobals());

describe("merged #74 precheck request/response contract", () => {
  it("uses apiFetch with explicit JSON headers and only DocRef fields in one POST", async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => valid() });
    const controller = new AbortController();
    const result = await createPrecheck("item", actor)([{ ...ref, relevance_score: 1, rank: 1 } as typeof ref], controller.signal);
    expect(result).toEqual(valid());
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/action-items/item/evidence/precheck");
    expect(init).toMatchObject({ method: "POST", signal: controller.signal, cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Actor-Id": "demo-user", "X-Actor-Role": "TBD", "X-Actor-Department": "QA" } });
    expect(JSON.parse(init.body)).toEqual({ documents: [ref] });
  });

  it.each([[], [ref, ref], Array.from({ length: 6 }, (_, i) => ({ ...ref, document_id: String(i) })), [{ ...ref, sha256: "" }]].map((documents) => ({ documents })))(
    "rejects an empty/duplicate/oversized/invalid batch without fetch", async ({ documents }) => {
      await expect(createPrecheck("item", actor)(documents, new AbortController().signal)).rejects.toThrow();
      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it("does not substitute an actor when request context is missing", async () => {
    const abort = new AbortController().signal;
    await expect(createPrecheck(null, actor)([ref], abort)).rejects.toThrow();
    await expect(createPrecheck("item", { ...actor, actor_id: "" })([ref], abort)).rejects.toThrow();
    await expect(createPrecheck("item", { ...actor, role: "" })([ref], abort)).rejects.toThrow();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    () => ({ ...valid(), final: true }),
    () => ({ ...valid(), action_item_id: "other" }),
    () => ({ ...valid(), results: [] }),
    () => ({ ...valid(), results: [{ ...valid().results[0], document: { ...ref, version: "old" } }] }),
    () => ({ ...valid(), results: [{ ...valid().results[0], verdict: "APPROVED" }] }),
    () => ({ ...valid(), results: [{ ...valid().results[0], findings: [{ message: 42 }] }] }),
  ])("rejects final/mismatched/incomplete or malformed responses instead of producing a badge", async (body) => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => body() });
    await expect(createPrecheck("item", actor)([ref], new AbortController().signal)).rejects.toThrow();
  });
});
