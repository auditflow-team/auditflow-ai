// QuickTop5 — 자동 검색 + AI 참고 답변 연결 (담당: 유수환, 2026-11-13 · 2026-11-14 최윤지 변경: Top 5는 항상 /auto-search)
//   실제 API → 항상 /auto-search(저장된 request_text) · 답변 패널만 플래그로 · 409 AUTO_SEARCH_BLOCKED → /search로 대체 + 알림 · 다른 오류 → 오류 표시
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
const REQUEST_TEXT = "CHG-1 변경 승인 기록 보여줘";
// /auto-search 응답 = /search/answer 칸 + query_source·request_text·scope·gate_warnings
const autoAnswered = { ...answered, hits: hits.map((h) => ({ ...h, section_path: null })), query_source: "REQUEST_TEXT" as const, request_text: REQUEST_TEXT,
  scope: { product_code: null, lot_code: null, change_number: "CHG-1" }, gate_warnings: [] };
const autoDocSearch = { ...autoAnswered, route: "DOCUMENT_SEARCH" as const, route_source: "disabled" as const,
  answer_status: "NOT_REQUESTED" as const, grounded_answer: null, claims: [], citations: [] };

const blocked = (...codes: string[]) => new ApiError(409, "INVALID_STATE_TRANSITION", "막힘", null, {
  reason: "AUTO_SEARCH_BLOCKED", findings: codes.map((code) => ({ code, severity: "BLOCKING", field: null, message: `${code} 사유` })) });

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
  it("플래그가 꺼져 있어도 실제 API는 /auto-search(저장된 request_text)로 Top 5를 보여 주고 답변 패널은 없다", async () => {
    auto.mockResolvedValue(autoDocSearch);
    renderTop5();
    expect(await screen.findByText("문서 1")).toBeTruthy();
    expect(auto).toHaveBeenCalledWith("A", "session", expect.objectContaining({ actor_id: "val-1" }), expect.any(AbortSignal));
    expect(plain).not.toHaveBeenCalled(); // 검색어를 화면이 만들지 않음 — 서버가 저장된 request_text로 검색
    expect(screen.queryByTestId("top5-fallback")).toBeNull();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
  });

  it("플래그가 꺼져 있으면 서버가 답변을 돌려줘도 답변 패널을 보여 주지 않는다 (Top 5만)", async () => {
    auto.mockResolvedValue(autoAnswered);
    renderTop5();
    expect(await screen.findByText("문서 2")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
    expect(screen.queryByText("승인일은 2025-07-18입니다.")).toBeNull();
  });

  it("플래그가 켜지면 /auto-search의 요약을 정확한 Top5 문서 카드 안에 보여 준다", async () => {
    flags.answerUi = true;
    auto.mockResolvedValue(autoAnswered);
    renderTop5();
    const panel = await screen.findByLabelText("문서별 요약");
    expect(auto).toHaveBeenCalledWith("A", "session", expect.objectContaining({ actor_id: "val-1" }), expect.any(AbortSignal));
    expect(plain).not.toHaveBeenCalled();
    expect(panel.textContent).toContain("승인일은 2025-07-18입니다.");
    // 요약은 출처가 가리키는 두 번째 카드 안에만 표시한다.
    const first = screen.getByText("문서 1");
    expect(first.closest("li")?.querySelector("[data-document-id]")).toBeNull();
    expect(panel.closest("li")).toBe(screen.getByText("문서 2").closest("li"));
  });

  it("근거 버튼을 누르면 그 문서 카드에서 인용 페이지로 PDF를 연다", async () => {
    flags.answerUi = true;
    auto.mockResolvedValue(autoAnswered);
    renderTop5();
    fireEvent.click(await screen.findByRole("button", { name: /근거 열기: 문서 2 3페이지/ }));
    expect(screen.getByRole("button", { name: "PDF 닫기" })).toBeTruthy();
    expect(await screen.findByText("PDF 여는 중…")).toBeTruthy();
  });

  it.each([false, true])("request_text가 없어서만 막히면(REQUEST_TEXT_MISSING) 기존 /search로 대체하고 대체 검색임을 알린다 (답변 플래그 %s)", async (flag) => {
    flags.answerUi = flag;
    auto.mockRejectedValue(blocked("REQUEST_TEXT_MISSING"));
    renderTop5();
    expect(await screen.findByText("문서 1")).toBeTruthy();
    expect(plain).toHaveBeenCalledOnce();
    expect(plain.mock.calls[0][0]).toMatchObject({ action_item_id: "A", query_text: "변경 승인 기록 CHG-1", top_k: 5 });
    expect(screen.getByTestId("top5-fallback").textContent).toContain("대체 검색");
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
  });

  it.each([
    [["SCOPE_FIELD_FORMAT"]],
    [["EVIDENCE_TYPE_REQUIRED"]],
    [["REQUEST_TEXT_SCOPE_MISMATCH"]],
    [["REQUEST_TEXT_MISSING", "SCOPE_MULTI_VALUE"]], // request_text 없음 + 다른 게이트 차단 → 대체하지 않음
    [[]], // 사유 없는 차단도 대체하지 않음
  ])("request_text 없음 외의 검증 게이트 차단 %j은 /search로 우회하지 않고 기존 오류를 보여 준다", async (codes) => {
    auto.mockRejectedValue(blocked(...codes));
    renderTop5();
    const alert = await screen.findByRole("alert");
    expect(plain).not.toHaveBeenCalled();
    expect(alert.textContent).toBe("관련 문서를 불러오지 못했습니다."); // main과 같은 오류 문구
    expect(screen.queryByTestId("top5-fallback")).toBeNull();
  });

  it("상태 때문에 막힌 409(AUTO_SEARCH_BLOCKED 아님)도 /search로 우회하지 않는다", async () => {
    auto.mockRejectedValue(new ApiError(409, "INVALID_STATE_TRANSITION", "검색할 수 없는 상태", null));
    renderTop5();
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(plain).not.toHaveBeenCalled();
  });

  it.each([false, true])("다른 오류는 /search로 숨기지 않고 오류로 보여 준다 (답변 플래그 %s)", async (flag) => {
    flags.answerUi = flag;
    auto.mockRejectedValue(new ApiError(403, "ACCESS_DENIED", "권한 없음", null));
    renderTop5();
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(plain).not.toHaveBeenCalled();
  });
});
