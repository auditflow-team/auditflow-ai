// POST /action-items/{id}/auto-search client + DocumentSummaries rendering of its response. No network: fetch is stubbed.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { ApiError } from "@/shared/api/client";
import type { SearchAnswerResponse } from "./answerApi";
import { autoSearch, verifyAutoSearchResponse, type AutoSearchResponse } from "./autoSearchApi";
import { DocumentAnswerSummary } from "./DocumentAnswerSummary";


function DocumentSummaries({ answer, onOpenCitation }: { answer: SearchAnswerResponse | AutoSearchResponse; onOpenCitation: (c: import('./answerApi').AnswerCitation) => void }) {
  return <>{answer.hits.map(h => <DocumentAnswerSummary key={h.document.document_id} document={h.document} answer={answer} onOpenCitation={onOpenCitation} />)}</>;
}

const doc = (i: number) => ({ document_id: `doc-${i}`, version: "v1", sha256: String(i).repeat(64) });
const hits = [1, 2].map((i) => ({ document: doc(i), title: `문서 ${i}`, snippet: `원문 ${i}`, page: i,
  relevance_score: 1 / i, rank: i, section_path: i === 1 ? "2. 일정" : null }));
const auto = (over: Partial<AutoSearchResponse> = {}): AutoSearchResponse => ({
  action_item_id: "A", query_source: "REQUEST_TEXT", request_text: "CHG-2507 변경 승인일 알려줘",
  scope: { product_code: null, lot_code: null, change_number: "CHG-2507" }, gate_warnings: [],
  route: "EVIDENCE_ANSWER", route_source: "jev", hits, answer_status: "ANSWERED", answer_reason: null,
  grounded_answer: "변경 승인일은 2025-07-18입니다.",
  claims: [{ statement: "변경 승인일은 2025-07-18입니다.", citation_id: "C1" }],
  citations: [{ citation_id: "C1", document: doc(2), title: "문서 2", page: 2, section_path: null,
    quote: "변경 승인일 2025-07-18" }],
  notice: "AI 참고 답변입니다.", ...over });
const noAnswer = { answer_status: "NO_EVIDENCE" as const, answer_reason: "MODEL_NO_EVIDENCE", grounded_answer: null,
  claims: [], citations: [] };
const actor = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };

function respond(status: number, body: unknown) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("verifyAutoSearchResponse", () => {
  it("accepts answered, no-evidence and document-search responses", () => {
    expect(verifyAutoSearchResponse(auto(), "A").request_text).toBe("CHG-2507 변경 승인일 알려줘");
    expect(verifyAutoSearchResponse(auto(noAnswer), "A").answer_status).toBe("NO_EVIDENCE");
    expect(verifyAutoSearchResponse(auto({ route: "DOCUMENT_SEARCH", answer_status: "NOT_REQUESTED", answer_reason: null,
      grounded_answer: null, claims: [], citations: [] }), "A").route).toBe("DOCUMENT_SEARCH");
    expect(verifyAutoSearchResponse(auto({ gate_warnings: [{ code: "REQUEST_TEXT_MULTI_VALUE", severity: "WARNING",
      field: "lot_code", message: "Lot가 여러 개입니다" }] }), "A").gate_warnings).toHaveLength(1);
  });

  it.each([
    ["other query source", auto({ query_source: "USER" as never })],
    ["empty request_text", auto({ request_text: "  " })],
    ["missing scope field", auto({ scope: { product_code: null, lot_code: null } as never })],
    ["scope of a wrong type", auto({ scope: { product_code: 1, lot_code: null, change_number: null } as never })],
    ["blocking finding in warnings", auto({ gate_warnings: [{ code: "X", severity: "BLOCKING", field: null, message: "m" }] })],
    ["malformed warning", auto({ gate_warnings: [{ code: "X" } as never] })],
    ["bad section_path", auto({ hits: [{ ...hits[0], section_path: 3 as never }, hits[1]] })],
    // the /search/answer rules still apply
    ["citation outside Top5", auto({ citations: [{ ...auto().citations[0], document: doc(9) }] })],
    ["NO_EVIDENCE that still carries text", auto({ answer_status: "NO_EVIDENCE" })],
    ["other action item", auto({ action_item_id: "B" })],
  ])("rejects %s", (_, value) => {
    expect(() => verifyAutoSearchResponse(value, "A")).toThrow();
  });
});

describe("autoSearch(actionItemId, auditSessionId, actor, signal)", () => {
  const call = (signal = new AbortController().signal) => autoSearch("A", "session", actor, signal);

  it("posts only the session id (no query text) and returns the verified SearchAnswerResponse", async () => {
    const fetch = respond(200, auto());
    vi.stubGlobal("fetch", fetch);
    const signal = new AbortController().signal;
    const out = await call(signal);
    expect(out.route).toBe("EVIDENCE_ANSWER");
    expect(out.claims[0].statement).toBe("변경 승인일은 2025-07-18입니다.");
    expect((out as AutoSearchResponse).request_text).toBe("CHG-2507 변경 승인일 알려줘");  // extra fields kept
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/action-items/A/auto-search");
    expect(init.method).toBe("POST");
    expect(init.signal).toBe(signal);
    expect(JSON.parse(init.body as string)).toEqual({ audit_session_id: "session" });
    expect((init.headers as Record<string, string>)["X-Actor-Id"]).toBe("val-1");
  });

  it("encodes the Action Item id in the path", async () => {
    const fetch = respond(200, auto({ action_item_id: "a/b" }));
    vi.stubGlobal("fetch", fetch);
    await autoSearch("a/b", "session", actor, new AbortController().signal);
    expect((fetch.mock.calls[0] as unknown as [string])[0]).toBe("/api/v1/action-items/a%2Fb/auto-search");
  });

  it("throws the 409 AUTO_SEARCH_BLOCKED ApiError unchanged, with details.reason / findings kept", async () => {
    const details = { reason: "AUTO_SEARCH_BLOCKED", findings: [{ code: "REQUEST_TEXT_MISSING", severity: "BLOCKING",
      field: "request_text", message: "request_text가 없습니다" }], warnings: [] };
    vi.stubGlobal("fetch", respond(409, { error: { code: "INVALID_STATE_TRANSITION", message: "막힘", request_id: "r",
      details } }));
    const err = await call().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.code).toBe("INVALID_STATE_TRANSITION");
    expect(err.details).toEqual(details);
    expect(err.details.reason).toBe("AUTO_SEARCH_BLOCKED");
  });

  it.each([
    [409, "INVALID_STATE_TRANSITION", {}],
    [403, "ACCESS_DENIED", {}],
    [404, "NOT_FOUND", {}],
    [503, "SEARCH_UNAVAILABLE", { reason: "SEARCH_NOT_CONFIGURED" }],
  ])("throws other API errors unchanged (%s %s)", async (status, code, details) => {
    vi.stubGlobal("fetch", respond(status, { error: { code, message: "m", request_id: "r", details } }));
    const err = await call().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code, err.details]).toEqual([status, code, details]);
  });

  it("rejects with AbortError when the request is cancelled", async () => {
    vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => new Promise((_, reject) => {
      init.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
    })));
    const controller = new AbortController();
    const pending = call(controller.signal);
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });

  it.each([
    ["auto-search field missing", { ...auto(), query_source: "USER" }],
    ["other action item", auto({ action_item_id: "B" })],
  ])("throws when the success body fails validation (%s)", async (_, body) => {
    vi.stubGlobal("fetch", respond(200, body));
    await expect(call()).rejects.toThrow();
  });

  it("retains validated hits but drops an optional citation outside Top5", async () => {
    vi.stubGlobal("fetch", respond(200, auto({ citations: [{ ...auto().citations[0], document: doc(9) }] })));
    const response = await call();
    expect(response.hits).toEqual(hits);
    expect(response.claims).toEqual([]);
    expect(response.citations).toEqual([]);
  });
});

describe("DocumentSummaries with an auto-search response", () => {
  beforeEach(() => { vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Network calls forbidden"); })); });

  it("shows only document summaries and sources without a repeated request sentence", () => {
    const open = vi.fn();
    render(<DocumentSummaries answer={auto({ gate_warnings: [{ code: "W", severity: "WARNING", field: null,
      message: "범위를 확인하세요" }] })} onOpenCitation={open} />);
    const panel = document.body;
    expect(screen.queryByTestId("auto-search-query")).toBeNull();
    expect(within(panel).getByText(/2025-07-18/)).toBeTruthy();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
    fireEvent.click(within(panel).getByRole("button", { name: "근거 열기: 문서 2 2페이지" }));
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ citation_id: "C1", page: 2 }));
  });

  it("shows no optional summary or notice for NO_EVIDENCE", () => {
    render(<DocumentSummaries answer={auto(noAnswer)} onOpenCitation={vi.fn()} />);
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("button", { name: /근거 열기/ })).toBeNull();
  });

  it("renders nothing for DOCUMENT_SEARCH", () => {
    const { container } = render(<DocumentSummaries answer={auto({ route: "DOCUMENT_SEARCH",
      answer_status: "NOT_REQUESTED", grounded_answer: null, claims: [], citations: [] })} onOpenCitation={vi.fn()} />);
    expect(container.innerHTML).toBe("");
  });

  it("a /search/answer response shows no request-sentence line (unchanged rendering)", () => {
    const { query_source: _q, request_text: _r, scope: _s, gate_warnings: _g, ...plain } = auto();
    render(<DocumentSummaries answer={plain as SearchAnswerResponse} onOpenCitation={vi.fn()} />);
    expect(screen.queryByTestId("auto-search-query")).toBeNull();
    expect(screen.getByText(/2025-07-18/)).toBeTruthy();
  });
});
