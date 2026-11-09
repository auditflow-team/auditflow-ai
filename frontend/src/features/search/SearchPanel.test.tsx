import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ActionItem, ActionItemStatus, EvidenceCandidate } from "@/shared/contracts";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { SearchPanel } from "./SearchPanel";
import { searchDocuments } from "./searchApi";

vi.mock("./searchApi", () => ({ searchDocuments: vi.fn() }));
const load = vi.mocked(searchDocuments);
const item = (id: string, status: ActionItemStatus = "ASSIGNED"): ActionItem => ({
  id, status, audit_session_id: "session", audit_request_id: "request", title: id,
  description: "", department_codes: ["QA"], evidence_type_codes: [], source: "MANUAL",
  product_code: null, lot_code: null, change_number: null,
});
const fixtures = Array.from({ length: 7 }, (_, i) => ({
  doc_key: `mock-${i}`, title: `Mock document ${i}`, relevance_score: (i + 1) / 10, page: i + 1, snippet: `source ${i}`, rank: i + 1,
  document: { document_id: `doc-${i}`, version: "v1", sha256: String(i).repeat(64) },
}));

function Probe() {
  const ctx = useBackRoomContext();
  return <><output aria-label="candidate count">{ctx.candidates.length}</output>
    <output aria-label="candidate payload">{JSON.stringify(ctx.candidates)}</output>
    <button onClick={() => ctx.candidates[0] && ctx.removeCandidate(ctx.candidates[0].document)}>Remove candidate</button></>;
}

function Harness({ initial = item("A") }: { initial?: ActionItem | null }) {
  const [selected, setSelected] = useState(initial);
  return <>
    <button onClick={() => setSelected(item("A"))}>Select A</button>
    <button onClick={() => setSelected(item("B", "COLLECTING"))}>Select B</button>
    <button onClick={() => setSelected(item("A", "QA_REVIEW"))}>Review A</button>
    <BackRoomFrame context={{ audit_session_id: "session", action_item_id: selected?.id ?? null,
      department_code: "QA", actor: { actor_id: "tester", role: "TBD", department_code: "QA" } }}
      actionList={<Probe />} searchPanel={<SearchPanel actionItem={selected ?? undefined} />} />
  </>;
}

async function search() {
  fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "Mock" } });
  fireEvent.click(screen.getByRole("button", { name: "검색" }));
  await screen.findByText("5건 · 문서 버전별 최대 5건");
}

beforeEach(() => {
  load.mockReset();
  load.mockResolvedValue(fixtures.slice(0, 5));
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Network calls forbidden"); }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Search adapter with real BackRoom Context", () => {
  it("retains the legacy Mock loader for its existing consumers", async () => {
    const actual = await vi.importActual<typeof import("@/features/evidence/api")>("@/features/evidence/api");
    const results = await actual.listMockSearchResults("00000000-0000-4000-8000-0000000000b1");
    expect(results.length).toBeGreaterThan(0);
    expect(results[0]).toHaveProperty("document.sha256");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("transfers only the clicked candidate, blocks duplicates, and reflects removal", async () => {
    render(<Harness />);
    await search();
    expect(screen.getByLabelText("candidate count").textContent).toBe("0");
    const send = screen.getAllByRole("button", { name: "후보로 보내기" })[0];
    fireEvent.click(send);
    fireEvent.click(send);
    expect(screen.getByLabelText("candidate count").textContent).toBe("1");
    const expected: EvidenceCandidate = { document: fixtures[0].document, title: fixtures[0].title, relevance_score: fixtures[0].relevance_score };
    expect(JSON.parse(screen.getByLabelText("candidate payload").textContent!)).toEqual([expected]);
    expect((screen.getByRole("button", { name: "보냄" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText("Remove candidate"));
    expect(screen.queryByRole("button", { name: "보냄" })).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("clears query, results, candidates and sent state on A → B → A", async () => {
    render(<Harness />);
    await search();
    fireEvent.click(screen.getAllByRole("button", { name: "후보로 보내기" })[0]);
    for (const name of ["Select B", "Select A"]) {
      fireEvent.click(screen.getByText(name));
      expect((screen.getByLabelText("검색어") as HTMLInputElement).value).toBe("");
      expect(screen.queryAllByRole("listitem")).toHaveLength(0);
      expect(screen.queryByRole("button", { name: "보냄" })).toBeNull();
      expect(screen.getByLabelText("candidate count").textContent).toBe("0");
    }
    await search();
    expect(screen.getAllByRole("button", { name: "후보로 보내기" })).toHaveLength(5);
  });

  it.each(["DRAFT", "CONFIRMED", "SUBMITTED", "QA_REVIEW", "AUDIT_READY"] as const)("disables search in %s", (status) => {
    render(<Harness initial={item("A", status)} />);
    expect((screen.getByLabelText("검색어") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "검색" }) as HTMLButtonElement).disabled).toBe(true);
    expect(load).not.toHaveBeenCalled();
  });

  it("disables search without an Action Item", () => {
    render(<Harness initial={null} />);
    expect((screen.getByRole("button", { name: "검색" }) as HTMLButtonElement).disabled).toBe(true);
    expect(load).not.toHaveBeenCalled();
  });

  it.each(["ASSIGNED", "COLLECTING"] as const)("allows search in %s and preserves API Top 5 order and source fields", async (status) => {
    load.mockResolvedValue(fixtures.slice(0, 5));
    render(<Harness initial={item("A", status)} />);
    await search();
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(5);
    expect(within(rows[0]).getByText("Mock document 0")).toBeTruthy();
    expect(screen.getAllByText(/페이지: [1-5]/)).toHaveLength(5);
    expect(screen.getAllByText(/원문 snippet: source/)).toHaveLength(5);
    expect(load).toHaveBeenCalledWith(expect.objectContaining({ action_item_id: "A", audit_session_id: "session", top_k: 5 }), expect.objectContaining({ actor_id: "tester" }), expect.any(AbortSignal));
    expect(fetch).not.toHaveBeenCalled();
  });

  it("clears results when the current item becomes unsearchable", async () => {
    render(<Harness />);
    await search();
    fireEvent.click(screen.getByText("Review A"));
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect((screen.getByLabelText("검색어") as HTMLInputElement).disabled).toBe(true);
  });

  it("ignores a late response from the previous item", async () => {
    let resolve!: (value: typeof fixtures) => void;
    load.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "Mock" } });
    fireEvent.click(screen.getByRole("button", { name: "검색" }));
    fireEvent.click(screen.getByText("Select B"));
    expect(load.mock.calls[0][2].aborted).toBe(true);
    await act(async () => { resolve(fixtures); });
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.getByLabelText("candidate count").textContent).toBe("0");
  });
});
