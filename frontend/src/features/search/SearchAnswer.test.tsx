import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ActionItem } from "@/shared/contracts";
import { BackRoomFrame } from "@/features/back-room-frame/BackRoomFrame";
import { SearchPanel } from "./SearchPanel";
import { searchDocuments } from "./searchApi";
import { searchWithAnswer, verifyAnswerResponse, type SearchAnswerResponse } from "./answerApi";

vi.mock("./searchApi", async (orig) => ({ ...(await orig<typeof import("./searchApi")>()), searchDocuments: vi.fn() }));
vi.mock("./answerApi", async (orig) => ({ ...(await orig<typeof import("./answerApi")>()), searchWithAnswer: vi.fn() }));
const plain = vi.mocked(searchDocuments);
const answered = vi.mocked(searchWithAnswer);

const item: ActionItem = { id: "A", status: "ASSIGNED", audit_session_id: "session", audit_request_id: "r", title: "A",
  description: "", department_codes: ["QA"], evidence_type_codes: [], source: "MANUAL", product_code: null,
  lot_code: null, change_number: null };
const doc = (i: number) => ({ document_id: `doc-${i}`, version: "v1", sha256: String(i).repeat(64) });
const hits = [1, 2].map((i) => ({ document: doc(i), title: `문서 ${i}`, snippet: `원문 ${i}`, page: i,
  relevance_score: 1 / i, rank: i }));
const base = (over: Partial<SearchAnswerResponse>): SearchAnswerResponse => ({
  action_item_id: "A", route: "EVIDENCE_ANSWER", route_source: "jev", hits, answer_status: "ANSWERED",
  answer_reason: null, grounded_answer: "승인일은 2025-07-18입니다.",
  claims: [{ statement: "승인일은 2025-07-18입니다.", citation_id: "C1" }],
  citations: [{ citation_id: "C1", document: doc(2), title: "문서 2", page: 3, section_path: "2. 일정",
    quote: "변경 승인일 2025-07-18" }],
  notice: "AI 참고 답변입니다.", ...over });
const docSearch = base({ route: "DOCUMENT_SEARCH", answer_status: "NOT_REQUESTED", grounded_answer: null, claims: [],
  citations: [] });

function Harness({ answer }: { answer?: boolean }) {
  return <BackRoomFrame context={{ audit_session_id: "session", action_item_id: "A", department_code: "QA",
    actor: { actor_id: "tester", role: "TBD", department_code: "QA" } }}
    actionList={<div />} searchPanel={<SearchPanel actionItem={item} answer={answer} />} />;
}

async function run(text = "승인일 알려줘") {
  fireEvent.change(screen.getByLabelText("검색어"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "검색" }));
  await screen.findByText("2건 · 문서 버전별 최대 5건");
}

beforeEach(() => {
  plain.mockReset(); answered.mockReset();
  plain.mockResolvedValue(hits);
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Network calls forbidden"); }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("verifyAnswerResponse", () => {
  it("accepts consistent DOCUMENT_SEARCH and EVIDENCE_ANSWER responses", () => {
    expect(verifyAnswerResponse(docSearch, "A").route).toBe("DOCUMENT_SEARCH");
    expect(verifyAnswerResponse(base({}), "A").citations[0].page).toBe(3);
    expect(verifyAnswerResponse(base({ answer_status: "NO_EVIDENCE", answer_reason: "MODEL_NO_EVIDENCE",
      grounded_answer: null, claims: [], citations: [] }), "A").answer_status).toBe("NO_EVIDENCE");
  });
  it.each([
    ["citation outside Top5", base({ citations: [{ ...base({}).citations[0], document: doc(9) }] })],
    ["claim without citation", base({ claims: [{ statement: "x", citation_id: "C9" }] })],
    ["DOCUMENT_SEARCH with an answer", base({ route: "DOCUMENT_SEARCH" })],
    ["NO_EVIDENCE that still carries text", base({ answer_status: "NO_EVIDENCE" })],
    ["unknown status", base({ answer_status: "APPROVED" as never })],
    ["other action item", base({ action_item_id: "B" })],
    ["bad page", base({ citations: [{ ...base({}).citations[0], page: 0 }] })],
    ["section_path of a wrong type", base({ citations: [{ ...base({}).citations[0], section_path: 3 as never }] })],
  ])("rejects %s", (_, value) => {
    expect(() => verifyAnswerResponse(value, "A")).toThrow();
  });
});

describe("SearchPanel answer mode", () => {
  it("default mode is unchanged: only POST /search, no answer panel", async () => {
    render(<Harness />);
    await run();
    expect(plain).toHaveBeenCalledTimes(1);
    expect(answered).not.toHaveBeenCalled();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
    expect(screen.getAllByRole("button", { name: "후보로 보내기" })).toHaveLength(2);
  });

  it("DOCUMENT_SEARCH keeps the Top5 and shows no generated answer", async () => {
    answered.mockResolvedValue(docSearch);
    render(<Harness answer />);
    await run("문서 보여줘");
    expect(plain).not.toHaveBeenCalled();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
    expect(screen.getAllByRole("button", { name: "PDF 열람" })).toHaveLength(2);
  });

  it("EVIDENCE_ANSWER shows the reference answer, and a citation opens the cited page in the existing viewer", async () => {
    answered.mockResolvedValue(base({}));
    render(<Harness answer />);
    await run();
    const panel = screen.getByLabelText("문서별 요약");
    expect(within(panel).getByText(/2025-07-18/)).toBeTruthy();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
    // source line is visible without expanding anything: title, document id, page and the original section heading
    const source = within(panel).getByTestId("citation-source").textContent ?? "";
    expect(panel.getAttribute("data-document-id")).toBe(doc(2).document_id);
    expect(source).toContain("3페이지");
    expect(source).toContain("2. 일정");
    fireEvent.click(within(panel).getByRole("button", { name: /근거 열기: 문서 2 3페이지/ }));
    // the existing PDF viewer selection is used (same as "PDF 열람"), candidates are not touched
    expect(screen.getAllByRole("button", { name: "후보로 보내기" })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: "PDF 열람" })).toHaveLength(2);
  });

  it.each([
    ["NO_EVIDENCE", /근거를 찾지 못해 답변을 만들지 않았습니다/],
    ["UNAVAILABLE", /지금은 AI 참고 답변을 만들 수 없습니다/],
  ] as const)("%s keeps Top5 without an optional summary or failure notice", async (status, text) => {
    answered.mockResolvedValue(base({ answer_status: status, answer_reason: "X", grounded_answer: null, claims: [],
      citations: [] }));
    render(<Harness answer />);
    await run();
    expect(screen.queryByText(text)).toBeNull();
    expect(screen.getAllByRole("button", { name: "후보로 보내기" })).toHaveLength(2);
  });
});

describe("citation source line", () => {
  it("shows the page only (no invented heading) when the cited chunk has no section heading (document preface)", async () => {
    answered.mockResolvedValue(base({ citations: [{ ...base({}).citations[0], section_path: null }] }));
    render(<Harness answer />);
    await run();
    const source = within(screen.getByLabelText("문서별 요약")).getByTestId("citation-source").textContent;
    expect(source?.replace(/\s+/g, " ").trim()).toBe("출처: 3페이지");
    expect(source).not.toContain("소제목 없음");
    expect(source).not.toContain("머리말");
  });
});
