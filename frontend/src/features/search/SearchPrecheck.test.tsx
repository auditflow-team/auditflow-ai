import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { listMockSearchResults } from "@/features/evidence/api";
import type { ActionItem, ActionItemStatus, DocRef } from "@/shared/contracts";
import type { PrecheckResponse } from "./precheckApi";
import { PrecheckedSearchPanel } from "./PrecheckedSearchPanel";

vi.mock("@/features/evidence/api", () => ({ listMockSearchResults: vi.fn() }));
const hits = Array.from({ length: 7 }, (_, index) => ({
  document: { document_id: `00000000-0000-4000-8000-${String(index + 1).padStart(12, "0")}`, version: "v1", sha256: String(index + 1).repeat(64) },
  title: `Search fixture ${index}`, relevance_score: 1 - index / 10, doc_key: `fixture-${index}`,
}));
function result(documents: DocRef[], id = "A", verdict?: "CLEAR" | "BLOCKING"): PrecheckResponse {
  return { action_item_id: id, final: false, rule_set_version: "rules-fixture", context_check_status: "RUN", checked_at: "2026-11-06T00:00:00Z",
    results: documents.map((document, index) => ({ document, verdict: verdict ?? (index === 0 ? "BLOCKING" : index === 1 ? "WARNING" : "CLEAR"),
      findings: verdict ? [] : index < 2 ? [{ error_code: "POTENTIAL_GAP", severity: index === 0 ? "BLOCKING" : "WARNING", rule_id: `RULE-${index}`, document, message: "Advisory fixture finding" }] : [],
    })) };
}
const reply = (body: unknown) => ({ ok: true, status: 200, json: async () => body });
function Probe() {
  const ctx = useBackRoomContext();
  return <output aria-label="candidate count">{ctx.candidates.length}</output>;
}
function Harness({ id = "A", actor = "demo-user", role = "ASSIGNEE", status = "ASSIGNED" }: { id?: string; actor?: string; role?: string; status?: ActionItemStatus }) {
  const item: ActionItem = { id, status, audit_session_id: "session", audit_request_id: "request", title: "item", description: "",
    evidence_type_codes: [], department_codes: ["QA"], source: "MANUAL", product_code: null, lot_code: null, change_number: null };
  return <BackRoomFrame context={{ audit_session_id: "session", action_item_id: id, department_code: "QA",
    actor: { actor_id: actor, role, department_code: null } }} actionList={<Probe />}
    searchPanel={<PrecheckedSearchPanel actionItem={item} />} />;
}
const fetchMock = vi.fn();
async function search() {
  fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "fixture" } });
  fireEvent.click(screen.getByRole("button", { name: "Mock 검색" }));
  await screen.findAllByRole("listitem");
}
beforeEach(() => {
  vi.mocked(listMockSearchResults).mockReset().mockResolvedValue(hits);
  fetchMock.mockReset().mockImplementation(async (_url, init) => reply(result(JSON.parse(init.body).documents)));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Top 5 advisory batch precheck", () => {
  it("sends one batch, maps results by full DocRef, preserves rank/score and changes no selection/state", async () => {
    fetchMock.mockImplementation(async (_url, init) => {
      const body = result(JSON.parse(init.body).documents);
      return reply({ ...body, results: body.results.reverse() });
    });
    render(<Harness />);
    await search();
    await screen.findByText(/BLOCKING · 미리 검사: 막는 오류/);
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(5);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/action-items/A/evidence/precheck");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ documents: hits.slice(0, 5).map((hit) => hit.document) });
    for (const [index, row] of rows.entries()) {
      expect(within(row).getByRole("heading").textContent).toBe(hits[index].title);
      expect(within(row).getByText(new RegExp(`관련도: ${hits[index].relevance_score.toFixed(2)}`))).toBeTruthy();
    }
    expect(within(rows[0]).getByText(/BLOCKING · 미리 검사:/)).toBeTruthy();
    expect(within(rows[1]).getByText(/WARNING · 미리 검사:/)).toBeTruthy();
    expect(within(rows[2]).getByText(/CLEAR ·/)).toBeTruthy();
    expect(screen.getByText(/참고용 검사이며 최종 승인 결과가 아닙니다/)).toBeTruthy();
    expect(screen.getByLabelText("candidate count").textContent).toBe("0");
    const send = within(rows[0]).getByRole("button", { name: "후보로 보내기" });
    expect((send as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(send);
    fireEvent.click(within(rows[0]).getByRole("button", { name: "PDF 열람" }));
    expect(screen.getByLabelText("candidate count").textContent).toBe("1");
    expect(fetchMock).toHaveBeenCalledTimes(1); // no selection/status/log API or repeat batch
  });

  it("shows loading without a premature CLEAR, then flags NOT_CONNECTED", async () => {
    let finish!: (value: ReturnType<typeof reply>) => void;
    fetchMock.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    render(<Harness />);
    await search();
    expect(screen.getByText("Top 5 미리 검사 중…")).toBeTruthy();
    expect(screen.queryByText(/CLEAR ·/)).toBeNull();
    await act(async () => { finish(reply({ ...result(hits.slice(0, 5).map((hit) => hit.document), "A", "CLEAR"), context_check_status: "NOT_CONNECTED" })); });
    expect(screen.getAllByText(/CLEAR ·/)).toHaveLength(5);
    expect(screen.getByText(/본문 검사 미연결/)).toBeTruthy();
  });

  it.each([403, 404, 409, 422, 503])("shows HTTP %s as unavailable, not a document BLOCKING verdict", async (status) => {
    fetchMock.mockResolvedValue({ ok: false, status, statusText: "failure", json: async () => ({ error: { code: "ERROR", message: "secret-server-path", details: {}, request_id: "id" } }) });
    render(<Harness />);
    await search();
    expect((await screen.findByRole("alert")).textContent).toContain("미리 검사 불가");
    expect(screen.getAllByText("미리 검사 불가")).toHaveLength(5);
    expect(screen.queryByText(/BLOCKING · 미리 검사:/)).toBeNull();
    expect(screen.queryByText(/CLEAR ·/)).toBeNull();
    expect(screen.queryByText(/secret-server-path/)).toBeNull();
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByLabelText("candidate count").textContent).toBe("0");
  });

  it("ignores an old Action Item response and clears state on A → B → A", async () => {
    let finish!: (value: ReturnType<typeof reply>) => void;
    fetchMock.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    fetchMock.mockImplementation(async (_url, init) => reply(result(JSON.parse(init.body).documents, "B", "CLEAR")));
    const { rerender } = render(<Harness />);
    await search();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const oldSignal = fetchMock.mock.calls[0][1].signal;
    rerender(<Harness id="B" />);
    expect(oldSignal.aborted).toBe(true);
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    await search();
    await screen.findAllByText(/CLEAR ·/);
    await act(async () => { finish(reply(result(hits.slice(0, 5).map((hit) => hit.document), "A", "BLOCKING"))); });
    expect(screen.queryByText(/BLOCKING · 미리 검사:/)).toBeNull();
    expect(screen.getAllByText(/CLEAR ·/)).toHaveLength(5);
    rerender(<Harness id="A" />);
    expect(screen.queryByText(/CLEAR ·/)).toBeNull();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("rechecks identical refs after a new search and hides old badges while pending", async () => {
    render(<Harness />);
    await search();
    await screen.findByText(/BLOCKING · 미리 검사:/);
    let finish!: (value: ReturnType<typeof reply>) => void;
    fetchMock.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    fireEvent.click(screen.getByRole("button", { name: "Mock 검색" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/BLOCKING · 미리 검사:/)).toBeNull();
    expect(screen.getByText("Top 5 미리 검사 중…")).toBeTruthy();
    await act(async () => { finish(reply(result(hits.slice(0, 5).map((hit) => hit.document), "A", "CLEAR"))); });
    expect(screen.getAllByText(/CLEAR ·/)).toHaveLength(5);
  });

  it("discards the old search batch when different refs arrive, including late responses", async () => {
    let finish!: (value: ReturnType<typeof reply>) => void;
    fetchMock.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    const { unmount } = render(<Harness />);
    await search();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const oldSignal = fetchMock.mock.calls[0][1].signal;
    vi.mocked(listMockSearchResults).mockResolvedValue(hits.slice(5));
    fetchMock.mockImplementation(async (_url, init) => reply(result(JSON.parse(init.body).documents, "A", "CLEAR")));
    fireEvent.click(screen.getByRole("button", { name: "Mock 검색" }));
    await screen.findAllByText(/CLEAR ·/);
    expect(oldSignal.aborted).toBe(true);
    await act(async () => { finish(reply(result(hits.slice(0, 5).map((hit) => hit.document), "A", "BLOCKING"))); });
    expect(screen.queryByText(/BLOCKING · 미리 검사:/)).toBeNull();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getAllByText(/CLEAR ·/)).toHaveLength(2);
    unmount();
    expect(fetchMock.mock.calls[1][1].signal.aborted).toBe(true);
  });

  it("clears user-specific results and sends the next actor's unchanged headers", async () => {
    const { rerender } = render(<Harness />);
    await search();
    await screen.findByText(/BLOCKING · 미리 검사:/);
    rerender(<Harness actor="demo-limited" />);
    expect(screen.queryByText(/BLOCKING · 미리 검사:/)).toBeNull();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    await search();
    await screen.findByText(/BLOCKING · 미리 검사:/);
    expect(fetchMock.mock.calls[1][1].headers["X-Actor-Id"]).toBe("demo-limited");
  });

  it("invalidates results when the same demo user switches roles", async () => {
    const { rerender } = render(<Harness actor="head-1" role="QA" />);
    await search();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const signal = fetchMock.mock.calls[0][1].signal;
    rerender(<Harness actor="head-1" role="QA_HEAD" />);
    expect(signal.aborted).toBe(true);
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    await search();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(fetchMock.mock.calls[1][1].headers).toMatchObject({ "X-Actor-Id": "head-1", "X-Actor-Role": "QA_HEAD" });
  });

  it("does not call precheck for empty results or unsearchable status", async () => {
    vi.mocked(listMockSearchResults).mockResolvedValue([]);
    const { rerender } = render(<Harness />);
    fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "fixture" } });
    fireEvent.click(screen.getByRole("button", { name: "Mock 검색" }));
    await screen.findByText("검색 결과가 없습니다.");
    expect(fetchMock).not.toHaveBeenCalled();
    rerender(<Harness status="QA_REVIEW" />);
    expect((screen.getByRole("button", { name: "Mock 검색" }) as HTMLButtonElement).disabled).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
