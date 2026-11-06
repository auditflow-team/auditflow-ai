import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ActionItem, ActionItemStatus } from "@/shared/contracts";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { listMockSearchResults, selectEvidence } from "@/features/evidence/api";
import { createPdfFixture } from "@/features/pdf-viewer/__fixtures__/pdfFixture";
import type { PdfAccessResult, ResolvePdf } from "@/features/pdf-viewer/PdfEvidenceViewer";
import { SearchPanel } from "./SearchPanel";

vi.mock("@/features/evidence/api", () => ({ listMockSearchResults: vi.fn(), selectEvidence: vi.fn() }));
const searchMock = vi.mocked(listMockSearchResults);
const hits = [1, 2].map((page) => ({
  doc_key: `fixture-${page}`, title: `PDF fixture ${page}`, page, snippet: `Isolated fixture page ${page}`,
  relevance_score: 1 - page / 10,
  document: { document_id: `fixture-${page}`, version: "test-v1", sha256: String(page).repeat(64) },
}));
const allowed: ResolvePdf = async (document) => ({
  status: "allowed", document, source: { kind: "blob", blob: createPdfFixture() },
});
function Candidates() {
  const ctx = useBackRoomContext();
  return <output aria-label="candidate count">{ctx.candidates.length}</output>;
}
function Harness({ id = "A", actor = "viewer", status = "ASSIGNED", resolvePdf }: {
  id?: string; actor?: string; status?: ActionItemStatus; resolvePdf?: ResolvePdf;
}) {
  const actionItem: ActionItem = {
    id, status, title: id, description: "", audit_session_id: "session", audit_request_id: "request",
    evidence_type_codes: [], department_codes: ["QA"], source: "MANUAL",
    product_code: null, lot_code: null, change_number: null,
  };
  return <BackRoomFrame context={{ audit_session_id: "session", action_item_id: id, department_code: "QA",
    actor: { actor_id: actor, role: "TBD", department_code: "QA" } }} actionList={<Candidates />}
    searchPanel={<SearchPanel actionItem={actionItem} resolvePdf={resolvePdf} />} />;
}
async function search() {
  fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "fixture" } });
  fireEvent.click(screen.getByRole("button", { name: "Mock 검색" }));
  await screen.findByText("2건 · 문서 버전별 최대 5건");
}
async function selectAndOpen(index = 0) {
  fireEvent.click(screen.getAllByRole("button", { name: "PDF 열람" })[index]);
  fireEvent.click(screen.getByRole("button", { name: "PDF 열기" }));
  return screen.findByTitle(`${hits[index].title} PDF · ${hits[index].page}페이지`);
}
beforeEach(() => {
  searchMock.mockReset();
  searchMock.mockResolvedValue(hits);
  vi.mocked(selectEvidence).mockClear();
  URL.createObjectURL = vi.fn(() => "blob:http://localhost/integration-fixture");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Real network forbidden"); }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Back Room search → PDF integration", () => {
  it("passes the chosen DocRef/title/page, opens the fixture and keeps candidate delivery separate", async () => {
    const resolvePdf = vi.fn<ResolvePdf>(allowed);
    render(<Harness resolvePdf={resolvePdf} />);
    await search();
    expect(resolvePdf).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "PDF 열람" })[1]);
    const viewer = screen.getByRole("region", { name: "PDF 증빙 열람" });
    expect(within(viewer).getByText(hits[1].title)).toBeTruthy();
    for (const value of Object.values(hits[1].document)) expect(within(viewer).getByText(value)).toBeTruthy();
    expect(resolvePdf).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "PDF 열기" }));
    const frame = await screen.findByTitle(`${hits[1].title} PDF · 2페이지`);
    expect(frame.getAttribute("src")).toBe("blob:http://localhost/integration-fixture#page=2");
    expect(resolvePdf).toHaveBeenCalledWith(hits[1].document, expect.any(AbortSignal));
    expect(screen.getByLabelText("candidate count").textContent).toBe("0");
    fireEvent.click(within(screen.getAllByRole("listitem")[1]).getByRole("button", { name: "후보로 보내기" }));
    expect(screen.getByLabelText("candidate count").textContent).toBe("1");
    expect(resolvePdf).toHaveBeenCalledTimes(1);
    expect(selectEvidence).not.toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("has no live file resolver by default and keeps missing page/snippet honest", async () => {
    searchMock.mockResolvedValue(hits.map(({ page: _page, snippet: _snippet, ...hit }) => hit));
    render(<Harness />);
    await search();
    fireEvent.click(screen.getAllByRole("button", { name: "PDF 열람" })[0]);
    expect(screen.getByText(/파일 열람 API와 ACL 연결 전/)).toBeTruthy();
    expect((screen.getByText("PDF 열기") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getAllByText(/페이지: Mock 미제공/)).toHaveLength(2);
    expect(screen.getAllByText(/원문 snippet: Mock 미제공/)).toHaveLength(2);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("closes the previous PDF when another result is selected", async () => {
    const resolvePdf = vi.fn<ResolvePdf>(allowed);
    render(<Harness resolvePdf={resolvePdf} />);
    await search();
    await selectAndOpen();
    fireEvent.click(screen.getAllByRole("button", { name: "PDF 열람" })[1]);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:http://localhost/integration-fixture");
    expect(resolvePdf).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByText("PDF 열기"));
    await screen.findByTitle(`${hits[1].title} PDF · 2페이지`);
    expect(resolvePdf).toHaveBeenLastCalledWith(hits[1].document, expect.any(AbortSignal));
  });

  it.each(["pending", "empty", "error"] as const)("resets PDF immediately on another search (%s)", async (outcome) => {
    render(<Harness resolvePdf={allowed} />);
    await search();
    await selectAndOpen();
    if (outcome === "pending") searchMock.mockReturnValueOnce(new Promise(() => {}));
    if (outcome === "empty") searchMock.mockResolvedValueOnce([]);
    if (outcome === "error") searchMock.mockRejectedValueOnce(new Error("fixture"));
    fireEvent.click(screen.getByRole("button", { name: "Mock 검색" }));
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(screen.getByText(/검색 결과에서 열람할 문서를 선택/)).toBeTruthy();
    expect(URL.revokeObjectURL).toHaveBeenCalled();
    if (outcome === "empty") await screen.findByText("검색 결과가 없습니다.");
    if (outcome === "error") await screen.findByRole("alert");
  });

  it("does not restore the PDF/search selection on Action Item A → B → A", async () => {
    const resolvePdf = vi.fn<ResolvePdf>(allowed);
    const { rerender } = render(<Harness resolvePdf={resolvePdf} />);
    await search();
    await selectAndOpen();
    rerender(<Harness id="B" resolvePdf={resolvePdf} />);
    rerender(<Harness id="A" resolvePdf={resolvePdf} />);
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(screen.getByText(/검색 결과에서 열람할 문서를 선택/)).toBeTruthy();
    await search();
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(resolvePdf).toHaveBeenCalledTimes(1);
  });

  it("resets results and the PDF when actor or searchability changes", async () => {
    const { rerender } = render(<Harness resolvePdf={allowed} />);
    await search();
    await selectAndOpen();
    rerender(<Harness actor="other" resolvePdf={allowed} />);
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    await search();
    await selectAndOpen();
    rerender(<Harness actor="other" status="QA_REVIEW" resolvePdf={allowed} />);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect((screen.getByRole("button", { name: "Mock 검색" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("displays access denial without opening a fallback URL or registering evidence", async () => {
    const resolvePdf = vi.fn<ResolvePdf>().mockResolvedValue({ status: "forbidden" });
    render(<Harness resolvePdf={resolvePdf} />);
    await search();
    fireEvent.click(screen.getAllByRole("button", { name: "PDF 열람" })[0]);
    fireEvent.click(screen.getByText("PDF 열기"));
    expect((await screen.findByRole("alert")).textContent).toContain("권한이 없습니다");
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(selectEvidence).not.toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("aborts pending file authorization when new results are requested", async () => {
    let finish!: (value: PdfAccessResult) => void;
    const resolvePdf = vi.fn<ResolvePdf>(() => new Promise((resolve) => { finish = resolve; }));
    render(<Harness resolvePdf={resolvePdf} />);
    await search();
    fireEvent.click(screen.getAllByRole("button", { name: "PDF 열람" })[0]);
    fireEvent.click(screen.getByText("PDF 열기"));
    fireEvent.click(screen.getByRole("button", { name: "Mock 검색" }));
    expect(resolvePdf.mock.calls[0][1].aborted).toBe(true);
    await act(async () => { finish(await allowed(hits[0].document, new AbortController().signal)); });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
  });
});
