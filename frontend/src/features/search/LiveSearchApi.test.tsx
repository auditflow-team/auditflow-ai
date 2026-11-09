import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { EvidencePanel } from "@/features/evidence/EvidencePanel";
import { InternalPdfSearchPanel } from "./InternalPdfSearchPanel";
import { verifySearchResponse } from "./searchApi";
import { createPdfFixture } from "@/features/pdf-viewer/__fixtures__/pdfFixture";
import type { ActionItem, SearchHit } from "@/shared/contracts";

// Real feature adapters and panels; only the HTTP boundary is simulated.
vi.mock("@/mocks", async (importOriginal) => ({ ...await importOriginal<typeof import("@/mocks")>(), USE_MOCK: false }));
const item: ActionItem = {
  id: "00000000-0000-4000-8000-0000000000b1", audit_session_id: "00000000-0000-4000-8000-000000000001",
  audit_request_id: "00000000-0000-4000-8000-0000000000a1", title: "Validation", description: "",
  evidence_type_codes: ["VALIDATION"], department_codes: ["VALIDATION"], status: "ASSIGNED", source: "MANUAL",
  product_code: "P-01", lot_code: "L-2507", change_number: "CHG-2507",
};
const hits: SearchHit[] = Array.from({ length: 5 }, (_, i) => ({
  document: { document_id: `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`, version: "v1", sha256: "a".repeat(64) },
  title: `API document ${i + 1}`, page: i + 2, snippet: `Extracted page ${i + 2}`, relevance_score: 1 - i / 10, rank: i + 1,
}));
const actor = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const failure = (status: number) => response({ error: { code: "FAILURE", message: "Request failed", details: {}, request_id: "test" } }, status);
const http = vi.fn<typeof fetch>();
let selections: { document: SearchHit["document"]; status: string; title: string }[];
let client: QueryClient;
function mount() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><BackRoomFrame context={{
    audit_session_id: item.audit_session_id, action_item_id: item.id, actor, department_code: "VALIDATION",
  }} actionList={<span>Actions</span>} searchPanel={<InternalPdfSearchPanel actionItem={item} />} evidencePanel={<EvidencePanel />} /></QueryClientProvider>);
}
function search() {
  fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "  validation scope  " } });
  fireEvent.click(screen.getByRole("button", { name: "검색" }));
}
beforeEach(() => {
  selections = [];
  http.mockReset().mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.endsWith("/search")) return response({ action_item_id: item.id, hits });
    if (url.includes("/file?")) return new Response(createPdfFixture(), { headers: { "Content-Type": "application/pdf" } });
    if (url.endsWith("/evidence") && init?.method === "POST") {
      selections = [{ document: JSON.parse(String(init.body)).document, status: "SELECTED", title: hits[0].title }];
      return response(selections[0], 201);
    }
    if (url.endsWith("/evidence")) return response({ action_item_id: item.id, status: selections.length ? "COLLECTING" : "ASSIGNED",
      row_version: 1, selections, open_tickets: [], latest_validation: null });
    throw new Error(`Unexpected request: ${url}`);
  });
  vi.stubGlobal("fetch", http);
  URL.createObjectURL = vi.fn(() => "blob:http://localhost/pdf");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => { cleanup(); client?.clear(); vi.unstubAllGlobals(); });

describe("Live API adapters with controlled HTTP", () => {
  it("searches with real IDs/actor, preserves Top5, views the source page, registers through the existing evidence panel and refreshes", async () => {
    mount(); search();
    await screen.findByText("5건 · 문서 버전별 최대 5건");
    const request = http.mock.calls.find(([url]) => String(url).endsWith("/search"))!;
    expect(JSON.parse(String(request[1]?.body))).toEqual({ audit_session_id: item.audit_session_id, action_item_id: item.id,
      query_text: "validation scope", top_k: 5 });
    expect(request[1]?.headers).toMatchObject({ "Content-Type": "application/json", "X-Actor-Id": "val-1",
      "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION" });
    expect(screen.getByText("제품: P-01 · Lot: L-2507")).toBeTruthy();
    const panel = screen.getByRole("region", { name: "문서 검색" });
    expect(within(panel).getAllByRole("listitem")).toHaveLength(5);
    expect(within(panel).getByText(/문서 00000000-0000-4000-8000-000000000001/)).toBeTruthy();
    expect(within(panel).getByText("원문 snippet: Extracted page 2")).toBeTruthy();
    fireEvent.click(within(panel).getAllByRole("button", { name: "PDF 열람" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "PDF 열기" }));
    expect((await screen.findByTitle("API document 1 PDF · 2페이지")).getAttribute("src")).toBe("blob:http://localhost/pdf#page=2");
    const file = http.mock.calls.find(([url]) => String(url).includes("/file?"))!;
    const url = new URL(String(file[0]), "http://localhost");
    expect(url.pathname).toBe(`/api/v1/documents/${hits[0].document.document_id}/file`);
    expect(url.searchParams.get("action_item_id")).toBe(item.id);
    expect(url.searchParams.get("version")).toBe("v1");
    expect(url.searchParams.get("sha256")).toBe(hits[0].document.sha256);
    expect(file[1]?.headers).toMatchObject({ "X-Actor-Id": "val-1" });
    fireEvent.click(within(panel).getAllByRole("button", { name: "후보로 보내기" })[0]);
    const choose = await screen.findByRole("button", { name: "선택" });
    fireEvent.click(choose);
    await screen.findByRole("button", { name: "선택됨" });
    const posts = http.mock.calls.filter(([url, init]) => String(url).endsWith("/evidence") && init?.method === "POST");
    expect(posts).toHaveLength(1);
    expect(posts[0][0]).toBe(`/api/v1/action-items/${item.id}/evidence`);
    expect(JSON.parse(String(posts[0][1]?.body))).toEqual({ document: hits[0].document });
    expect(posts[0][1]?.headers).toMatchObject({ "Content-Type": "application/json", "X-Actor-Id": "val-1" });
    expect(http.mock.calls.filter(([url, init]) => String(url).endsWith("/evidence") && !init?.method).length).toBeGreaterThanOrEqual(2);
    fireEvent.click(screen.getByRole("button", { name: "선택됨" }));
    expect(http.mock.calls.filter(([, init]) => init?.method === "POST" && String(init.body).includes('"document"'))).toHaveLength(1);
  });

  it.each([401, 403, 500, 503])("distinguishes search HTTP %s without rendering stale hits", async (status) => {
    http.mockImplementation(async (url) => String(url).endsWith("/search") ? failure(status)
      : response({ action_item_id: item.id, status: "ASSIGNED", selections: [], open_tickets: [] }));
    mount(); search();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(status === 401 ? "인증이 필요" : status === 403 ? "검색 권한이 없습니다" : "불러오지 못했습니다");
    expect(screen.queryByText("API document 1")).toBeNull();
  });

  it("shows pending and empty states without a Mock fallback", async () => {
    let finish!: (response: Response) => void;
    http.mockImplementation(async (url) => String(url).endsWith("/search") ? new Promise<Response>((resolve) => { finish = resolve; })
      : response({ action_item_id: item.id, status: "ASSIGNED", selections: [], open_tickets: [] }));
    mount(); search();
    expect((screen.getByRole("button", { name: "검색 중…" }) as HTMLButtonElement).disabled).toBe(true);
    finish(response({ action_item_id: item.id, hits: [] }));
    await screen.findByText("검색 결과가 없습니다.");
    expect(screen.queryByText("API document 1")).toBeNull();
  });

  it.each([409, 500])("keeps evidence unselected and displays registration HTTP %s", async (status) => {
    const original = http.getMockImplementation()!;
    http.mockImplementation(async (url, init) => String(url).endsWith("/evidence") && init?.method === "POST"
      ? failure(status) : original(url, init));
    mount(); search();
    await screen.findByText("5건 · 문서 버전별 최대 5건");
    fireEvent.click(screen.getAllByRole("button", { name: "후보로 보내기" })[0]);
    fireEvent.click(await screen.findByRole("button", { name: "선택" }));
    await screen.findByText(/Request failed/);
    expect(screen.queryByRole("button", { name: "선택됨" })).toBeNull();
    await waitFor(() => expect((screen.getByRole("button", { name: "선택" }) as HTMLButtonElement).disabled).toBe(false));
  });
});

describe("Search response validation", () => {
  it.each([
    null, {}, { action_item_id: "wrong", hits }, { action_item_id: item.id, hits: [...hits, hits[0]] },
    ...[{ page: 0 }, { page: 1.5 }, { rank: 2 }, { snippet: null }, { title: 2 }, { relevance_score: Infinity },
      { document: { ...hits[0].document, sha256: "invalid" } }].map((invalid) => ({ action_item_id: item.id, hits: [{ ...hits[0], ...invalid }] })),
    { action_item_id: item.id, hits: [hits[0], { ...hits[0], rank: 2 }] },
  ])("rejects malformed or mismatched responses: %#", (value) => {
    expect(() => verifySearchResponse(value, item.id)).toThrow();
  });
});
