import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { PdfEvidenceViewer, type PdfAccessResult, type PdfEvidence, type ResolvePdf } from "./PdfEvidenceViewer";
import { BackRoomPdfEvidenceViewer } from "./BackRoomPdfEvidenceViewer";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { createPdfFixture } from "./__fixtures__/pdfFixture";

const evidence: PdfEvidence = {
  title: "Isolated PDF fixture", page: 2,
  document: { document_id: "fixture-id", version: "test-v1", sha256: "f".repeat(64) },
};
const allowed = (): PdfAccessResult => ({ status: "allowed", document: evidence.document, source: { kind: "blob", blob: createPdfFixture() } });
const loader = () => vi.fn<ResolvePdf>().mockResolvedValue(allowed());
const frame = () => screen.getByTitle(/PDF · \d+페이지/) as HTMLIFrameElement;
async function open() {
  fireEvent.click(screen.getByRole("button", { name: "PDF 열기" }));
  return screen.findByTitle(/PDF · \d+페이지/);
}

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => "blob:http://localhost/fixture");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Network forbidden in fixture tests"); }));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("PDF Evidence Viewer", () => {
  it.each([undefined, null])("clears an open PDF when only resolver becomes %s, revokes once and reopens freshly", async (removed) => {
    vi.mocked(URL.createObjectURL)
      .mockReturnValueOnce("blob:http://localhost/first")
      .mockReturnValueOnce("blob:http://localhost/second");
    const resolvePdf = loader();
    const { rerender, unmount } = render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    await open();
    fireEvent.load(frame());
    fireEvent.change(screen.getByLabelText("페이지"), { target: { value: "1" } });
    fireEvent.click(screen.getByText("페이지 이동"));
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={removed} />);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(screen.queryByText("PDF 닫기")).toBeNull();
    expect(screen.queryByText("PDF를 불러오는 중…")).toBeNull();
    expect((screen.getByText("PDF 열기") as HTMLButtonElement).disabled).toBe(true);
    expect(resolvePdf.mock.calls[0][1].aborted).toBe(true);
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(1);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:http://localhost/first");
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(resolvePdf).toHaveBeenCalledTimes(1);
    await open();
    expect(frame().getAttribute("src")).toBe("blob:http://localhost/second#page=2");
    expect(resolvePdf).toHaveBeenCalledTimes(2);
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
    expect(URL.revokeObjectURL).toHaveBeenNthCalledWith(2, "blob:http://localhost/second");
  });

  it.each([undefined, null])("aborts a pending request when only resolver becomes %s and ignores its late result", async (removed) => {
    let finish!: (result: PdfAccessResult) => void;
    const resolvePdf = vi.fn<ResolvePdf>()
      .mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }))
      .mockResolvedValue(allowed());
    const { rerender } = render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    fireEvent.click(screen.getByText("PDF 열기"));
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={removed} />);
    expect(resolvePdf.mock.calls[0][1].aborted).toBe(true);
    expect(screen.queryByText("PDF를 불러오는 중…")).toBeNull();
    await act(async () => { finish(allowed()); });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    await open();
    expect(resolvePdf).toHaveBeenCalledTimes(2);
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  });

  it("removes an authorized HTTPS frame when the resolver is removed", async () => {
    const resolvePdf = vi.fn<ResolvePdf>().mockResolvedValue({
      status: "allowed", document: evidence.document,
      source: { kind: "url", url: "https://files.example.test/authorized" },
    });
    const { rerender } = render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    await open();
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={evidence} />);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();
    expect(resolvePdf.mock.calls[0][1].aborted).toBe(true);
  });

  it("shows title and all DocRef fields without resolving before open", () => {
    const resolvePdf = loader();
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    expect(screen.getByText(evidence.title)).toBeTruthy();
    for (const value of Object.values(evidence.document)) expect(screen.getByText(value)).toBeTruthy();
    expect(resolvePdf).not.toHaveBeenCalled();
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
  });

  it("opens on SearchHit.page, reports loading, closes and reauthorizes on reopen", async () => {
    const resolvePdf = loader();
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    await open();
    expect(frame().getAttribute("src")).toBe("blob:http://localhost/fixture#page=2");
    expect(screen.getByText("PDF를 불러오는 중…")).toBeTruthy();
    fireEvent.load(frame());
    expect(screen.queryByText("PDF를 불러오는 중…")).toBeNull();
    expect(resolvePdf).toHaveBeenCalledWith(evidence.document, expect.any(AbortSignal));
    fireEvent.click(screen.getByText("PDF 닫기"));
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:http://localhost/fixture");
    await open();
    expect(resolvePdf).toHaveBeenCalledTimes(2);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("moves to a page without requesting authorization again and validates input", async () => {
    const resolvePdf = loader();
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    await open();
    fireEvent.load(frame());
    fireEvent.change(screen.getByLabelText("페이지"), { target: { value: "1" } });
    fireEvent.click(screen.getByText("페이지 이동"));
    expect(frame().getAttribute("src")).toMatch(/#page=1$/);
    expect(resolvePdf).toHaveBeenCalledTimes(1);
    for (const invalid of ["0", "-1", "1.5", "abc"]) {
      fireEvent.change(screen.getByLabelText("페이지"), { target: { value: invalid } });
      fireEvent.click(screen.getByText("페이지 이동"));
      expect(screen.getByRole("alert").textContent).toContain("1 이상의 정수");
      expect(frame().getAttribute("src")).toMatch(/#page=1$/);
    }
  });

  it.each([undefined, 0, -1, 1.5, NaN])("uses page 1 for missing/invalid initial page %s", async (page) => {
    render(<PdfEvidenceViewer scopeKey="A" evidence={{ ...evidence, page }} resolvePdf={loader()} />);
    await open();
    expect(frame().getAttribute("src")).toMatch(/#page=1$/);
  });

  it.each([
    ["forbidden", "권한이 없습니다"], ["not-found", "문서를 찾을 수 없습니다"], ["unavailable", "준비되지 않았습니다"],
  ] as const)("handles %s without a PDF frame or public fallback URL", async (status, message) => {
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={vi.fn<ResolvePdf>().mockResolvedValue({ status })} />);
    fireEvent.click(screen.getByText("PDF 열기"));
    expect((await screen.findByRole("alert")).textContent).toContain(message);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows selection and unconnected API guidance without making a request", () => {
    const { rerender } = render(<PdfEvidenceViewer scopeKey="A" evidence={null} />);
    expect(screen.getByText(/검색 결과에서 열람할/)).toBeTruthy();
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={evidence} />);
    expect((screen.getByText("PDF 열기") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/파일 열람 API와 ACL 연결 전/)).toBeTruthy();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("handles a resolver rejection, frame error and explicit display failure", async () => {
    const resolvePdf = loader().mockRejectedValueOnce(new Error("Do not display confidential backend errors"));
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    fireEvent.click(screen.getByText("PDF 열기"));
    expect((await screen.findByRole("alert")).textContent).toContain("표시하지 못했습니다");
    expect(screen.queryByText(/confidential/)).toBeNull();
    fireEvent.click(screen.getByText("다시 시도"));
    await screen.findByTitle(/PDF ·/);
    fireEvent.error(frame());
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalled();
    fireEvent.click(screen.getByText("다시 시도"));
    await screen.findByTitle(/PDF ·/);
    fireEvent.click(screen.getByText("PDF가 보이지 않아요"));
    expect(screen.getByRole("alert").textContent).toContain("표시하지 못했습니다");
  });

  it("aborts close/unmount and ignores a late authorization response", async () => {
    let finish!: (result: PdfAccessResult) => void;
    const resolvePdf = vi.fn<ResolvePdf>(() => new Promise((resolve) => { finish = resolve; }));
    const { unmount } = render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    fireEvent.click(screen.getByText("PDF 열기"));
    fireEvent.click(screen.getByText("PDF 닫기"));
    expect(resolvePdf.mock.calls[0][1].aborted).toBe(true);
    await act(async () => { finish(allowed()); });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    unmount();
  });

  it("releases the Blob and closes on document/version/hash and scope changes", async () => {
    const resolvePdf = loader();
    const { rerender } = render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    await open();
    rerender(<PdfEvidenceViewer scopeKey="B" evidence={evidence} resolvePdf={resolvePdf} />);
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalled();
    await open();
    rerender(<PdfEvidenceViewer scopeKey="A" evidence={{ ...evidence, document: { ...evidence.document, sha256: "new-hash" } }} resolvePdf={resolvePdf} />);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
  });

  it.each(["document_id", "version", "sha256"] as const)("refuses mismatched authorized %s", async (field) => {
    const result = allowed();
    if (result.status !== "allowed") throw new Error("fixture");
    result.document = { ...evidence.document, [field]: "other" };
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={vi.fn<ResolvePdf>().mockResolvedValue(result)} />);
    fireEvent.click(screen.getByText("PDF 열기"));
    await screen.findByRole("alert");
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });

  it.each(["javascript:alert(1)", "data:application/pdf,test", "https://user:secret@example.test/doc", "http://external.test/doc"])("refuses unsafe URL %s", async (url) => {
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={vi.fn<ResolvePdf>().mockResolvedValue({
      status: "allowed", document: evidence.document, source: { kind: "url", url },
    })} />);
    fireEvent.click(screen.getByText("PDF 열기"));
    await screen.findByRole("alert");
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
  });

  it("accepts an adapter-authorized HTTPS URL and replaces only its page fragment", async () => {
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={vi.fn<ResolvePdf>().mockResolvedValue({
      status: "allowed", document: evidence.document, source: { kind: "url", url: "https://files.example.test/authorized?token=test#page=9" },
    })} />);
    await open();
    expect(frame().getAttribute("src")).toBe("https://files.example.test/authorized?token=test#page=2");
    expect(frame().getAttribute("referrerpolicy")).toBe("no-referrer");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("times out unresolved authorization and aborts it", async () => {
    vi.useFakeTimers();
    const resolvePdf = vi.fn<ResolvePdf>(() => new Promise(() => {}));
    render(<PdfEvidenceViewer scopeKey="A" evidence={evidence} resolvePdf={resolvePdf} />);
    fireEvent.click(screen.getByText("PDF 열기"));
    await act(async () => { vi.advanceTimersByTime(20_000); });
    expect(screen.getByRole("alert").textContent).toContain("표시하지 못했습니다");
    expect(resolvePdf.mock.calls[0][1].aborted).toBe(true);
  });

  it("Back Room adapter clears PDF on Action Item and actor changes without mutating candidates", async () => {
    const resolvePdf = loader();
    const view = (id: string | null, actor = "viewer") => <BackRoomFrame
      context={{ audit_session_id: "test-session", action_item_id: id, department_code: null,
        actor: { actor_id: actor, role: "TBD", department_code: null } }}
      actionList={<span>Actions</span>}
      searchPanel={<BackRoomPdfEvidenceViewer selection={{ actionItemId: "A", evidence }} resolvePdf={resolvePdf} />} />;
    const { rerender } = render(view("A"));
    await open();
    rerender(view("B"));
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(screen.getByText(/검색 결과에서 열람할/)).toBeTruthy();
    rerender(view("A"));
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    await open();
    rerender(view("A", "other-actor"));
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(resolvePdf).toHaveBeenCalledTimes(2);
  });
});
