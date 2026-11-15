// (PROPOSED, backup/gpt-document-focus) 문서별 소제목·근거 요약 — 응답 검증, 한 줄 표시, QuickTop5 카드 연결. 네트워크 없음.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActionItem } from "@/shared/contracts";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import { autoSearch, verifyAutoSearchResponse, verifyDocumentFocus, type AutoSearchResponse, type DocumentFocus } from "./autoSearchApi";
import { DocumentFocusLine } from "./DocumentFocusLine";

const flags = vi.hoisted(() => ({ answerUi: true }));
vi.mock("@/mocks", async (orig) => ({ ...(await orig<typeof import("@/mocks")>()), USE_MOCK: false }));
vi.mock("./answerApi", async (orig) => ({
  ...(await orig<typeof import("./answerApi")>()),
  get EVIDENCE_ANSWER_UI() { return flags.answerUi; },
}));
vi.mock("./autoSearchApi", async (orig) => ({ ...(await orig<typeof import("./autoSearchApi")>()), autoSearch: vi.fn() }));
vi.mock("./precheckApi", () => ({ createPrecheck: () => undefined }));
vi.mock("./SearchPrecheck", () => ({ useSearchPrecheck: () => null, PrecheckBadge: () => null }));
vi.mock("@/features/pdf-viewer/InlinePdf", () => ({
  InlinePdf: ({ page }: { page: number }) => <p data-testid="inline-pdf">PDF {page}페이지</p>,
}));
vi.mock("@/features/pdf-viewer/internalPdfApi", () => ({ createInternalPdfResolver: () => () => new Promise(() => {}) }));

const { QuickTop5 } = await import("@/features/back-room/QuickTop5");
const autoMock = vi.mocked(autoSearch);

const doc = (i: number) => ({ document_id: `doc-${i}`, version: "v1", sha256: String(i).repeat(64) });
const hits = [1, 2, 3].map((i) => ({ document: doc(i), title: `문서 ${i}`, snippet: `DOC-${i} | v1`, page: 1,
  relevance_score: 1 / i, rank: i, section_path: null }));
const answeredFocus = (i: number): DocumentFocus => ({ document: doc(i), status: "ANSWERED", reason: null,
  section_path: "5. 결과 > 5.1 판정", page: 4, summary: `Lot L-24${i} 시험 결과는 적합입니다.` });
const empty = (i: number, status: DocumentFocus["status"], reason: string): DocumentFocus => ({ document: doc(i), status,
  reason, section_path: null, page: null, summary: null });
const focus = [answeredFocus(1), empty(2, "NO_EVIDENCE", "MODEL_NOT_FOUND"), empty(3, "UNVERIFIED", "UNSUPPORTED_FACT")];
const response = (over: Partial<AutoSearchResponse> = {}): AutoSearchResponse => ({
  action_item_id: "A", query_source: "REQUEST_TEXT", request_text: "Lot L-241 시험 결과", gate_warnings: [],
  scope: { product_code: null, lot_code: "L-241", change_number: null }, route: "EVIDENCE_ANSWER", route_source: "jev",
  hits, answer_status: "NO_EVIDENCE", answer_reason: "MODEL_NO_EVIDENCE", grounded_answer: null, claims: [], citations: [],
  notice: "AI 참고 답변입니다.", document_focus: focus, ...over });

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("verifyDocumentFocus", () => {
  it("keeps one entry per hit in hit order; absent or empty means off", () => {
    expect(verifyAutoSearchResponse(response(), "A").document_focus).toEqual(focus);
    const { document_focus: _omit, ...older } = response();
    expect(verifyAutoSearchResponse(older, "A").document_focus).toEqual([]);
    expect(verifyAutoSearchResponse(response({ document_focus: [] }), "A").document_focus).toEqual([]);
  });

  it.each([
    ["not an array", { x: 1 }],
    ["fewer entries than hits", focus.slice(0, 2)],
    ["order differs from hits", [focus[1], focus[0], focus[2]]],
    ["other document (version mismatch)", [{ ...focus[0], document: { ...doc(1), version: "v2" } }, focus[1], focus[2]]],
    ["unknown status", [{ ...focus[0], status: "SUPPORTED" }, focus[1], focus[2]]],
    ["ANSWERED without summary", [{ ...focus[0], summary: " " }, focus[1], focus[2]]],
    ["ANSWERED without page", [{ ...focus[0], page: null }, focus[1], focus[2]]],
    ["bad page", [{ ...focus[0], page: 0 }, focus[1], focus[2]]],
    ["summary on a non-ANSWERED entry", [focus[0], { ...focus[1], summary: "추측" }, focus[2]]],
    ["section on a non-ANSWERED entry", [focus[0], focus[1], { ...focus[2], section_path: "4. 결과" }]],
    ["unknown answer scope", [{ ...focus[0], answer_scope: "MOST" as never }, focus[1], focus[2]]],
    ["bad source page", [{ ...focus[0], sources: [{ section_path: "5. 결과", page: 0 }] }, focus[1], focus[2]]],
    ["sources on a non-ANSWERED entry", [focus[0], { ...focus[1], sources: [{ section_path: "1. 범위", page: 1 }] }, focus[2]]],
  ])("rejects %s", (_, value) => {
    expect(() => verifyDocumentFocus(value, hits)).toThrow("Invalid document focus");
  });
});

describe("DocumentFocusLine", () => {
  it("shows one summary and its section source, and the source opens the evidence page (older server: one source)", () => {
    const onOpen = vi.fn();
    render(<DocumentFocusLine focus={answeredFocus(1)} onOpen={onOpen} />);
    const line = screen.getByTestId("document-focus");
    expect(line.textContent).toBe("요약: Lot L-241 시험 결과는 적합입니다.소제목 출처: 5. 결과 > 5.1 판정 (p.4)");
    expect(line.querySelectorAll("p")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "소제목 출처 5. 결과 > 5.1 판정 — 원문 4페이지 열기" }));
    expect(onOpen).toHaveBeenCalledWith(4);
  });

  it("lists every source of a v3 summary, each opening its own page", () => {
    const onOpen = vi.fn();
    const f = { ...answeredFocus(1), sources: [{ section_path: null, page: 1 }, { section_path: "2. 변경 요청 및 사유", page: 1 },
      { section_path: "8. 검토·승인", page: 4 }] };
    render(<DocumentFocusLine focus={f} onOpen={onOpen} />);
    expect(screen.getByTestId("document-focus").textContent).toContain(
      "소제목 출처: 문서 머리말 (p.1) · 2. 변경 요청 및 사유 (p.1) · 8. 검토·승인 (p.4)");
    expect(screen.getAllByRole("button")).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "소제목 출처 8. 검토·승인 — 원문 4페이지 열기" }));
    expect(onOpen).toHaveBeenCalledWith(4);
  });

  it("a partial answer is labelled 일부 답변", () => {
    render(<DocumentFocusLine focus={{ ...answeredFocus(1), answer_scope: "PARTIAL" }} onOpen={vi.fn()} />);
    expect(screen.getByTestId("document-focus").textContent).toContain("요약(일부 답변): Lot L-241 시험 결과는 적합입니다.");
  });

  it("evidence in the document header is shown as 문서 머리말", () => {
    render(<DocumentFocusLine focus={{ ...answeredFocus(1), section_path: null }} onOpen={vi.fn()} />);
    expect(screen.getByTestId("document-focus").textContent).toContain("소제목 출처: 문서 머리말");
  });

  it.each([
    ["NO_EVIDENCE", "근거를 찾지 못했습니다"],
    ["UNVERIFIED", "근거 확인에 실패해"],
    ["UNAVAILABLE", "만들 수 없습니다"],
  ] as const)("%s shows a status line and no summary or button", (status, text) => {
    render(<DocumentFocusLine focus={empty(1, status, "X")} onOpen={vi.fn()} />);
    expect(screen.getByTestId("document-focus").textContent).toContain(text);
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("QuickTop5 + document_focus", () => {
  const item = { id: "A", status: "ASSIGNED", audit_session_id: "session", audit_request_id: "r", title: "시험 결과",
    description: "", department_codes: ["QA"], evidence_type_codes: [], source: "MANUAL", product_code: null,
    lot_code: "L-241", change_number: null, assignee_id: "val-1" } as ActionItem;
  const renderTop5 = () => render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BackRoomProvider context={{ audit_session_id: "session", action_item_id: "A", department_code: "QA",
        actor: { actor_id: "val-1", role: "ASSIGNEE", department_code: "QA" } }}>
        <QuickTop5 item={item} />
      </BackRoomProvider>
    </QueryClientProvider>);

  beforeEach(() => {
    flags.answerUi = true;
    autoMock.mockReset();
    vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Network calls forbidden"); }));
  });

  it("puts each document's focus under its own card and opens the PDF at the summary page", async () => {
    autoMock.mockResolvedValue(response());
    renderTop5();
    await screen.findByText("문서 1");
    const cards = screen.getAllByRole("listitem");
    expect(cards.map((c) => within(c).getByTestId("document-focus").dataset.status)).toEqual(["ANSWERED", "NO_EVIDENCE", "UNVERIFIED"]);
    expect(within(cards[0]).getByTestId("document-focus").textContent).toContain("Lot L-241");
    fireEvent.click(within(cards[0]).getByRole("button", { name: /소제목 출처 .* 원문 4페이지 열기/ }));
    expect(within(cards[0]).getByTestId("inline-pdf").textContent).toBe("PDF 4페이지");
  });

  it("shows nothing extra for DOCUMENT_SEARCH, with the UI flag off, or when the server sent no focus", async () => {
    for (const [ui, res] of [
      [true, response({ route: "DOCUMENT_SEARCH", route_source: "jev", answer_status: "NOT_REQUESTED", answer_reason: null })],
      [false, response()],
      [true, response({ document_focus: [] })],
    ] as const) {
      flags.answerUi = ui;
      autoMock.mockResolvedValue(res);
      renderTop5();
      await screen.findByText("문서 1");
      expect(screen.getAllByRole("listitem")).toHaveLength(3);
      expect(screen.queryByTestId("document-focus")).toBeNull();
      cleanup();
    }
  });
});
