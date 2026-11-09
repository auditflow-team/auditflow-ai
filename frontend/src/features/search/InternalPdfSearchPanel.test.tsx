import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { InternalPdfSearchPanel } from "./InternalPdfSearchPanel";
import { searchDocuments } from "./searchApi";
import { createPdfFixture } from "@/features/pdf-viewer/__fixtures__/pdfFixture";
import type { ActionItem } from "@/shared/contracts";

vi.mock("./searchApi", () => ({ searchDocuments: vi.fn() }));
const ref = { document_id: "1fd064e6-6abf-56a9-92a7-1aef610b873b", version: "v2.0", sha256: "f".repeat(64) };
const hit = { document: ref, title: "Private fixture title", page: 2, rank: 1, snippet: "fixture snippet", relevance_score: 0.9, doc_key: "TEST" };
const item: ActionItem = { id: "00000000-0000-4000-8000-0000000000b1", audit_session_id: "session", audit_request_id: "request",
  title: "fixture", description: "", evidence_type_codes: [], department_codes: ["QA"], source: "MANUAL", status: "ASSIGNED",
  product_code: null, lot_code: null, change_number: null };
function Harness({ selected = item, user = "demo-user" }: { selected?: ActionItem; user?: string }) {
  return <BackRoomFrame context={{ audit_session_id: "session", action_item_id: selected.id, department_code: "QA",
    actor: { actor_id: user, role: "TBD", department_code: null } }} actionList={<span>Actions</span>}
    searchPanel={<InternalPdfSearchPanel actionItem={selected} />} />;
}
const fetchMock = vi.fn();
function reply(status = 200) {
  return { status, headers: new Headers({ "Content-Type": "application/pdf" }), blob: vi.fn().mockResolvedValue(createPdfFixture()),
    json: vi.fn(() => { throw new Error("Secret backend error body"); }) };
}
async function select() {
  fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "fixture" } });
  fireEvent.click(screen.getByRole("button", { name: "검색" }));
  fireEvent.click(await screen.findByRole("button", { name: "PDF 열람" }));
}
async function open() { await select(); fireEvent.click(screen.getByRole("button", { name: "PDF 열기" })); }
beforeEach(() => {
  vi.mocked(searchDocuments).mockReset().mockResolvedValue([hit]);
  fetchMock.mockReset().mockResolvedValue(reply());
  vi.stubGlobal("fetch", fetchMock);
  URL.createObjectURL = vi.fn(() => "blob:http://localhost/api-fixture");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Search adapter + internal file adapter (mocked HTTP)", () => {
  it("calls only #62 on explicit open, displays its Blob on page 2, and releases it on close", async () => {
    render(<Harness />);
    await select();
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("PDF 열기"));
    const frame = await screen.findByTitle(`${hit.title} PDF · 2페이지`);
    expect(frame.getAttribute("src")).toBe("blob:http://localhost/api-fixture#page=2");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toContain(`/api/v1/documents/${ref.document_id}/file?`);
    expect(fetchMock.mock.calls[0][1].headers["X-Actor-Id"]).toBe("demo-user");
    fireEvent.click(screen.getByText("PDF 닫기"));
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(1);
  });

  it.each([[401, "인증이 필요합니다"], [403, "권한이 없습니다"], [404, "문서를 찾을 수 없습니다"], [409, "버전 또는 해시가 일치하지 않습니다"], [503, "준비되지 않았습니다"]])(
    "distinguishes HTTP %s without exposing response metadata", async (status, message) => {
      const response = reply(Number(status));
      fetchMock.mockResolvedValue(response);
      render(<Harness />);
      await open();
      expect((await screen.findByRole("alert")).textContent).toContain(message);
      expect(response.json).not.toHaveBeenCalled();
      expect(response.blob).not.toHaveBeenCalled();
      expect(URL.createObjectURL).not.toHaveBeenCalled();
      expect(screen.queryByTitle(/PDF ·/)).toBeNull();
      if (status === 401 || status === 403) {
        const viewer = screen.getByRole("region", { name: "PDF 증빙 열람" });
        expect(within(viewer).queryByText(hit.title)).toBeNull();
        for (const value of Object.values(ref)) expect(within(viewer).queryByText(value)).toBeNull();
        fireEvent.click(screen.getByText("PDF 닫기"));
        expect(within(viewer).queryByText(hit.title)).toBeNull();
        for (const value of Object.values(ref)) expect(within(viewer).queryByText(value)).toBeNull();
      }
    },
  );

  it.each(["document_id", "version", "sha256"] as const)("disables PDF open with missing %s and never requests a file", async (field) => {
    vi.mocked(searchDocuments).mockResolvedValue([{ ...hit, document: { ...ref, [field]: "" } }]);
    render(<Harness />);
    await select();
    expect((screen.getByRole("button", { name: "PDF 열기" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole("alert").textContent).toContain("SHA-256");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("releases a PDF on Action Item/user change and unmount without silently reopening", async () => {
    const { rerender, unmount } = render(<Harness />);
    await open();
    await screen.findByTitle(/PDF ·/);
    rerender(<Harness selected={{ ...item, id: "00000000-0000-4000-8000-0000000000b2" }} />);
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(1);
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
    await open();
    await screen.findByTitle(/PDF ·/);
    rerender(<Harness user="demo-limited" />);
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
    await open();
    await screen.findByTitle(/PDF ·/);
    expect(fetchMock.mock.calls[2][1].headers["X-Actor-Id"]).toBe("demo-limited");
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(3);
  });

  it("aborts an in-flight fetch on close and ignores a late PDF response", async () => {
    let finish!: (value: ReturnType<typeof reply>) => void;
    fetchMock.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    render(<Harness />);
    await open();
    fireEvent.click(screen.getByText("PDF 닫기"));
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    await act(async () => { finish(reply()); });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(screen.queryByTitle(/PDF ·/)).toBeNull();
  });
});
