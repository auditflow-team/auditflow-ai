import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { transferableAbortController } from "node:util";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { EvidencePanel } from "@/features/evidence/EvidencePanel";
import { PrecheckedSearchPanel } from "./PrecheckedSearchPanel";
import { searchDocuments } from "./searchApi";
import { jsonActorHeaders } from "@/app/actor";
import { ApiError } from "@/shared/api/client";
import { USE_MOCK } from "@/mocks";
import type { ActionItem } from "@/shared/contracts";

// No fetch/API/encoder mocks. jsdom lacks native PDF rendering and blob URLs;
// assert real PDF bytes + viewer page URL, leaving native rendering to browser E2E.
const base = import.meta.env.VITE_API_BASE_URL;
const session = "00000000-0000-4000-8000-000000000001";
const actor = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };
const creator = { actor_id: "scribe-1", role: "SCRIBE", department_code: "QA" };
let item: ActionItem;
let client: QueryClient;
const blobs: Blob[] = [];
async function call(path: string, method = "GET", body?: unknown) {
  const result = await fetch(`${base}/api/v1${path}`, {
    method, headers: jsonActorHeaders(creator), body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!result.ok) throw new Error(`Setup request ${path}: HTTP ${result.status}`);
  return result.json();
}
beforeAll(async () => {
  if (process.env.SEARCH_LIVE_E2E !== "isolated" || !base) throw new Error("Run explicitly against an isolated E2E server: SEARCH_LIVE_E2E=isolated VITE_API_BASE_URL=http://127.0.0.1:8002");
  expect(USE_MOCK, "Set VITE_USE_MOCK=false for live evidence APIs").toBe(false);
  // Node's real fetch requires Node's AbortSignal rather than jsdom's implementation.
  vi.stubGlobal("AbortController", transferableAbortController().constructor);
  // Use an existing auditor from this seeded session, never an invented ID.
  const auditors = await call(`/audit-sessions/${session}/auditors`);
  if (!auditors || !Array.isArray(auditors.items) || auditors.items.length === 0) {
    throw new Error(`Live setup: no auditors returned for session ${session}; seed the isolated test DB first`);
  }
  const auditor = auditors.items[0];
  if (!auditor || auditor.audit_session_id !== session) {
    throw new Error(`Live setup: auditor does not belong to session ${session}`);
  }
  if (typeof auditor.auditor_id !== "string"
    || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(auditor.auditor_id)) {
    throw new Error("Live setup: auditor_id is missing or is not a UUID");
  }
  const request = await call("/audit-requests", "POST", { audit_session_id: session,
    auditor_id: auditor.auditor_id, raw_text: "Search frontend HTTP E2E validation report" });
  const created = await call("/action-items", "POST", { audit_request_id: request.audit_request_id,
    title: "Search frontend HTTP E2E", evidence_type_codes: ["VALIDATION"] });
  await call(`/action-items/${created.id}`, "PATCH", { product_code: "P-01", lot_code: "L-2507" });
  item = await call(`/action-items/${created.id}/confirm`, "POST", { unrestricted_scope_fields: ["change_number"] });
  expect(item.status).toBe("ASSIGNED");
  URL.createObjectURL = vi.fn((blob: Blob) => { blobs.push(blob); return "blob:http://localhost/live-pdf"; });
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => { cleanup(); client?.clear(); });
afterAll(() => vi.unstubAllGlobals());

describe("Real FastAPI search → PDF → evidence", () => {
  it("renders Top5, opens actual PDF bytes at the hit page, registers and refreshes the existing evidence panel", async () => {
    const expected = await searchDocuments({ audit_session_id: session, action_item_id: item.id,
      query_text: "Validation report", top_k: 5 }, actor, new AbortController().signal);
    expect(expected).toHaveLength(5);
    client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    render(<QueryClientProvider client={client}><BackRoomFrame context={{ audit_session_id: session,
      action_item_id: item.id, actor, department_code: "VALIDATION" }} actionList={<span>Live Action Item</span>}
      searchPanel={<PrecheckedSearchPanel actionItem={item} />} evidencePanel={<EvidencePanel />} /></QueryClientProvider>);
    fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "Validation report" } });
    fireEvent.click(screen.getByRole("button", { name: "검색" }));
    await screen.findByText("5건 · 문서 버전별 최대 5건", {}, { timeout: 120_000 });
    const search = screen.getByRole("region", { name: "문서 검색" });
    expect(within(search).getAllByRole("listitem")).toHaveLength(5);
    for (const hit of expected) expect(within(search).getByText(hit.title)).toBeTruthy();
    fireEvent.click(within(search).getAllByRole("button", { name: "PDF 열람" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "PDF 열기" }));
    const frame = await screen.findByTitle(`${expected[0].title} PDF · ${expected[0].page}페이지`);
    expect(frame.getAttribute("src")).toBe(`blob:http://localhost/live-pdf#page=${expected[0].page}`);
    expect(blobs[0].type).toBe("application/pdf");
    expect(blobs[0].size).toBeGreaterThan(100);
    const signature = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = reject;
      reader.readAsText(blobs[0].slice(0, 5));
    });
    expect(signature).toBe("%PDF-");
    fireEvent.click(within(search).getAllByRole("button", { name: "후보로 보내기" })[0]);
    fireEvent.click(await screen.findByRole("button", { name: "선택" }));
    await screen.findByRole("button", { name: "선택됨" });
    const status = await call(`/action-items/${item.id}/evidence`);
    expect(status.selections).toHaveLength(1);
    expect(status.selections[0].document).toEqual(expected[0].document);
    expect(status.status).toBe("COLLECTING");
    const duplicate = await fetch(`${base}/api/v1/action-items/${item.id}/evidence`, {
      method: "POST", headers: jsonActorHeaders(actor), body: JSON.stringify({ document: expected[0].document }),
    });
    expect(duplicate.status).toBe(409);
    expect((await duplicate.json()).error.code).toBe("INVALID_STATE_TRANSITION");
    expect((await call(`/action-items/${item.id}/evidence`)).selections).toHaveLength(1);
    await waitFor(() => expect((screen.getByRole("button", { name: "선택됨" }) as HTMLButtonElement).disabled).toBe(true));
  });

  it("rejects an unregistered actor with actual HTTP 403", async () => {
    await expect(searchDocuments({ audit_session_id: session, action_item_id: item.id,
      query_text: "Validation report", top_k: 5 }, { ...actor, actor_id: "unregistered-e2e-user" }, new AbortController().signal))
      .rejects.toMatchObject({ status: 403, code: "ACCESS_DENIED" } satisfies Partial<ApiError>);
  });
});
