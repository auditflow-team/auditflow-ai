// QuickTop5 — 자동 검색 + AI 참고 답변 연결 (담당: 유수환, 2026-11-13)
//   플래그 꺼짐 → 기존 /search · 켜짐 → /auto-search + 답변 패널 · 409 AUTO_SEARCH_BLOCKED → /search로 · 다른 오류 → 오류 표시
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActionItem } from "@/shared/contracts";
import { ApiError } from "@/shared/api/client";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import type { SearchAnswerResponse } from "@/features/search/answerApi";
import { searchDocuments } from "@/features/search/searchApi";
import { autoSearch } from "@/features/search/autoSearchApi";

const flags = vi.hoisted(() => ({ answerUi: false }));
vi.mock("@/mocks", async (orig) => ({ ...(await orig<typeof import("@/mocks")>()), USE_MOCK: false }));
vi.mock("@/features/search/answerApi", async (orig) => ({
  ...(await orig<typeof import("@/features/search/answerApi")>()),
  get EVIDENCE_ANSWER_UI() { return flags.answerUi; },
}));
vi.mock("@/features/search/searchApi", async (orig) => ({ ...(await orig<typeof import("@/features/search/searchApi")>()), searchDocuments: vi.fn() }));
vi.mock("@/features/search/autoSearchApi", () => ({ autoSearch: vi.fn() }));
// 미리 검사·PDF 열람은 이 테스트 범위 밖 (각 담당자 테스트에서 확인)
vi.mock("@/features/search/precheckApi", () => ({ createPrecheck: () => undefined }));
vi.mock("@/features/search/SearchPrecheck", () => ({ useSearchPrecheck: () => null, PrecheckBadge: () => null }));
vi.mock("@/features/pdf-viewer/internalPdfApi", () => ({ createInternalPdfResolver: () => () => new Promise(() => {}) }));

const { QuickTop5 } = await import("./QuickTop5");
const plain = vi.mocked(searchDocuments);
const auto = vi.mocked(autoSearch);

const item: ActionItem = {
  id: "A", status: "ASSIGNED", audit_session_id: "session", audit_request_id: "r", title: "변경 승인 기록",
  description: "", department_codes: ["QA"], evidence_type_codes: [], source: "MANUAL", product_code: null,
  lot_code: null, change_number: "CHG-1", assignee_id: "val-1",
} as ActionItem;
const doc = (i: number) => ({ document_id: `doc-${i}`, version: "v1", sha256: String(i).repeat(64) });
const hits = [1, 2].map((i) => ({ document: doc(i), title: `문서 ${i}`, snippet: `DOC-${i} | v1`, page: i, relevance_score: 1 / i, rank: i }));
const answered: SearchAnswerResponse = {
  action_item_id: "A", route: "EVIDENCE_ANSWER", route_source: "jev", hits, answer_status: "ANSWERED", answer_reason: null,
  grounded_answer: "승인일은 2025-07-18입니다.", claims: [{ statement: "승인일은 2025-07-18입니다.", citation_id: "C1" }],
  citations: [{ citation_id: "C1", document: doc(2), title: "문서 2", page: 3, section_path: "2. 일정", quote: "변경 승인일 2025-07-18" }],
  notice: "AI 참고 답변입니다.",
};

function renderTop5() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <BackRoomProvider context={{ audit_session_id: "session", action_item_id: "A", department_code: "QA",
        actor: { actor_id: "val-1", role: "ASSIGNEE", department_code: "QA" } }}>
        <QuickTop5 item={item} />
      </BackRoomProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  flags.answerUi = false;
  plain.mockReset().mockResolvedValue(hits);
  auto.mockReset();
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Network calls forbidden"); }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("QuickTop5 자동 검색 연결", () => {
  it("플래그가 꺼져 있으면 기존 /search만 쓰고 답변 패널이 없다", async () => {
    renderTop5();
    expect(await screen.findByText("문서 1")).toBeTruthy();
    expect(plain).toHaveBeenCalledOnce();
    expect(auto).not.toHaveBeenCalled();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
  });

  it("플래그가 켜지면 /auto-search의 Top 5와 그 위의 AI 참고 답변을 보여 준다", async () => {
    flags.answerUi = true;
    auto.mockResolvedValue(answered);
    renderTop5();
    const panel = await screen.findByRole("region", { name: "AI 참고 답변" });
    expect(auto).toHaveBeenCalledWith("A", "session", expect.objectContaining({ actor_id: "val-1" }), expect.any(AbortSignal));
    expect(plain).not.toHaveBeenCalled();
    expect(panel.textContent).toContain("승인일은 2025-07-18입니다.");
    // 답변 패널이 Top 5 카드보다 먼저(위에)
    const first = screen.getByText("문서 1");
    expect(panel.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("근거 버튼을 누르면 그 문서 카드에서 인용 페이지로 PDF를 연다", async () => {
    flags.answerUi = true;
    auto.mockResolvedValue(answered);
    renderTop5();
    fireEvent.click(await screen.findByRole("button", { name: "근거 열기: 문서 2 3페이지" }));
    expect(screen.getByRole("button", { name: "PDF 닫기" })).toBeTruthy();
    expect(await screen.findByText("PDF 여는 중…")).toBeTruthy();
  });

  it("자동 검색이 막히면(409 AUTO_SEARCH_BLOCKED) 답변 없이 기존 /search로 돌아간다", async () => {
    flags.answerUi = true;
    auto.mockRejectedValue(new ApiError(409, "INVALID_STATE_TRANSITION", "막힘", null, { reason: "AUTO_SEARCH_BLOCKED", findings: [] }));
    renderTop5();
    expect(await screen.findByText("문서 1")).toBeTruthy();
    expect(plain).toHaveBeenCalledOnce();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
  });

  it("다른 오류는 /search로 숨기지 않고 오류로 보여 준다", async () => {
    flags.answerUi = true;
    auto.mockRejectedValue(new ApiError(403, "ACCESS_DENIED", "권한 없음", null));
    renderTop5();
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(plain).not.toHaveBeenCalled();
  });
});
